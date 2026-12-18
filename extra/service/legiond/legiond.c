#define _GNU_SOURCE /* struct ucred / SO_PEERCRED */

#include "public.h"
#include "modules/output.h"
#include "modules/parseconf.h"
#include "modules/powerstate.h"
#include "modules/powerlimit.h"
#include "modules/setapply.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <sys/select.h>

#define events_max 10
#define BUF_LEN (events_max * (sizeof(struct inotify_event) + NAME_MAX + 1))

/*
 * Retry backoff when a watched sysfs file disappears (for example,
 * /sys/firmware/acpi/platform_profile is removed while legion_laptop is
 * unloaded during a DKMS update and recreated with a new inode on reload).
 * Starts fast so a quick modprobe -r / modprobe reload recovers almost
 * immediately, then doubles up to the cap to avoid unnecessary wakeups if
 * the module stays unloaded.
 */
#ifndef WATCH_RETRY_INITIAL_MS
#define WATCH_RETRY_INITIAL_MS 100L
#endif
#ifndef WATCH_RETRY_MAX_MS
#define WATCH_RETRY_MAX_MS 5000L
#endif

struct watch_entry {
	const char *path;
	const char *label;
	int wd;
	bool retry;
	bool optional;
	bool was_attached;
};

struct watch_state {
	int fd;
	struct watch_entry entries[3];
	size_t count;
	long retry_delay_ms;
	struct timespec next_retry;
};

/* type-safe maximum for the select(2) fd set */
#define max_fd(a, b)                \
	({                          \
		typeof(a) _a = (a); \
		typeof(b) _b = (b); \
		_a > _b ? _a : _b;  \
	})

static LEGIOND_CONFIG config;
static int delayed; /* user supplied fanset delay in seconds, 0 = none */
static bool triggered; /* set_all has run since the last fanset command */
static int server_fd = -1;
static timer_t timerid;
static long delay_s_default;
static long delay_ns_default;

/*
 * Serializes access to config/delayed/triggered between the SIGEV_THREAD
 * timer thread and the main loop (socket commands).  It also serializes
 * hardware writes (set_all/set_cpu), which must never run concurrently.
 */
static pthread_mutex_t state_lock = PTHREAD_MUTEX_INITIALIZER;

static volatile sig_atomic_t terminate_requested;
static int signal_pipe[2] = { -1, -1 };

/* reload config, warning visibly when the file is missing or malformed */
static void reload_config(void)
{
	if (parseconf(&config) != 0)
		fprintf(stderr,
			"legiond: failed to parse %s, keeping previous config\n",
			config_path);
}

static void clear_socket(void)
{
	if (access(socket_path, F_OK) != -1)
		remove(socket_path);
}

/* registered via atexit(): unlinks the socket on SIGTERM and normal exit */
static void cleanup_socket(void)
{
	if (server_fd >= 0)
		close(server_fd);
	clear_socket();
}

/*
 * Async-signal-safe.  Only writes to the self-pipe and sets a flag; real
 * cleanup happens when the main loop observes the pipe and returns.
 */
static void term_handler([[maybe_unused]] int signum)
{
	int saved_errno = errno;
	ssize_t ignored = write(signal_pipe[1], "", 1);
	(void)ignored;
	errno = saved_errno;
	terminate_requested = 1;
}

static void timer_handler([[maybe_unused]] union sigval sigev_value)
{
	pretty("config reload start");
	pthread_mutex_lock(&state_lock);
	reload_config();
	pretty("config reload end");
	pretty("set_all start");
	set_all(get_powerstate(), &config);

	if (delayed)
		delayed = 0;

	triggered = true;
	pretty("set_all end");
	pthread_mutex_unlock(&state_lock);
}

static int set_timer(long delay_s, long delay_ns)
{
	struct itimerspec its = {
		.it_value = { .tv_sec = delay_s, .tv_nsec = delay_ns },
		.it_interval = { 0 },
	};
	if (timer_settime(timerid, 0, &its, NULL) == -1) {
		perror("timer_settime");
		return -1;
	}
	return 0;
}

/*
 * Reads one fixed-size request without blocking forever when a client
 * connects but stalls mid-transfer.  Caps the wait at a total of 5 s.
 */
static int recv_request(int fd, LEGIOND_REQUEST *request)
{
	size_t received = 0;
	struct timespec deadline;
	if (clock_gettime(CLOCK_MONOTONIC, &deadline) != -1)
		deadline.tv_sec += 5;

	while (received < sizeof(*request)) {
		struct timespec now;
		if (clock_gettime(CLOCK_MONOTONIC, &now) != -1 &&
		    (now.tv_sec > deadline.tv_sec ||
		     (now.tv_sec == deadline.tv_sec &&
		      now.tv_nsec > deadline.tv_nsec)))
			return -1;

		struct pollfd pfd = { .fd = fd, .events = POLLIN };
		int ready = poll(&pfd, 1, 2000);
		if (ready == -1 && errno == EINTR)
			continue;
		if (ready <= 0)
			return -1;

		ssize_t n = recv(fd, (char *)request + received,
				 sizeof(*request) - received, 0);
		if (n <= 0)
			return -1;
		received += (size_t)n;
	}
	return 0;
}

/* only root may drive the fan/power hardware through the control socket */
static bool is_root_peer(int fd)
{
	struct ucred cred = { 0 };
	socklen_t len = sizeof(cred);

	if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len) == -1)
		return false;
	return cred.uid == 0;
}

static void handle_command(const LEGIOND_REQUEST *request)
{
	pthread_mutex_lock(&state_lock);
	switch (request->cmd) {
	case CMD_FANSET:
		// delayed means user use legiond-ctl fanset with a parameter
		triggered = false;
		if (delayed > 0) {
			printf("extend delay\n");
			if (set_timer(delayed, 0) == -1)
				delayed = 0;
		} else if (request->delay_s <= 0) {
			// <= 0 is an authoritative reset to the default delay
			printf("reset timer\n");
			if (set_timer(delay_s_default, delay_ns_default) ==
			    -1) {
				delayed = 0;
				break;
			}
			delayed = 0;
		} else {
			printf("reset timer with delay %d s\n",
			       request->delay_s);
			if (set_timer(request->delay_s, 0) == -1) {
				delayed = 0;
				break;
			}
			delayed = request->delay_s;
		}
		break;
	case CMD_CPUSET:
		if (triggered == true) {
			pretty("set_cpu start");
			POWER_STATE state = get_powerstate();
			int result = set_cpu(state, &config);
			if (result != 0)
				printf("set_cpu failed: %d\n", result);
			/* reapply with the cpu tweaks, which get lost the same way */
			result = set_cpu_powerlimit(state, &config);
			if (result != 0)
				printf("set_cpu_powerlimit failed: %d\n",
				       result);
			pretty("set_cpu end");
		} else {
			printf("do nothing\n");
		}
		break;
	case CMD_RELOAD:
		pretty("config reload start");
		reload_config();
		set_all(get_powerstate(), &config);
		/* set_all has just run, so the config is current again. Without
		 * this a later CMD_CPUSET would keep printing "do nothing" until
		 * a pending fanset timer fired, even though this reload applied
		 * everything the cpuset would have applied.
		 */
		triggered = true;
		pretty("config reload end");
		break;
	default:
		printf("do nothing\n");
		break;
	}
	pthread_mutex_unlock(&state_lock);
}

static struct timespec timespec_add_ms(struct timespec ts, long ms)
{
	if (ms <= 0)
		return ts;

	ts.tv_sec += ms / 1000;
	ts.tv_nsec += (ms % 1000) * 1000000L;
	if (ts.tv_nsec >= 1000000000L) {
		ts.tv_sec += 1;
		ts.tv_nsec -= 1000000000L;
	}
	return ts;
}

/* true when a >= b */
static bool timespec_ge(struct timespec a, struct timespec b)
{
	if (a.tv_sec != b.tv_sec)
		return a.tv_sec > b.tv_sec;
	return a.tv_nsec >= b.tv_nsec;
}

static struct timeval timespec_remaining_tv(struct timespec now,
					    struct timespec deadline)
{
	if (timespec_ge(now, deadline))
		return (struct timeval){ .tv_sec = 0, .tv_usec = 0 };

	time_t sec = deadline.tv_sec - now.tv_sec;
	long nsec = deadline.tv_nsec - now.tv_nsec;
	if (nsec < 0) {
		sec -= 1;
		nsec += 1000000000L;
	}
	/* round up so select() does not wake up just shy of the deadline */
	suseconds_t usec = (suseconds_t)((nsec + 999) / 1000);
	if (usec >= 1000000) {
		sec += 1;
		usec -= 1000000;
	}
	return (struct timeval){ .tv_sec = sec, .tv_usec = usec };
}

static bool watch_has_pending_retries(const struct watch_state *ws)
{
	for (size_t i = 0; i < ws->count; i++) {
		if (ws->entries[i].retry)
			return true;
	}
	return false;
}

static void watch_schedule_retry(struct watch_state *ws, bool reset_backoff)
{
	if (reset_backoff || ws->retry_delay_ms <= 0) {
		ws->retry_delay_ms = WATCH_RETRY_INITIAL_MS;
	} else {
		ws->retry_delay_ms *= 2;
		if (ws->retry_delay_ms > WATCH_RETRY_MAX_MS)
			ws->retry_delay_ms = WATCH_RETRY_MAX_MS;
	}

	struct timespec now = { 0 };
	if (clock_gettime(CLOCK_MONOTONIC, &now) == 0)
		ws->next_retry = timespec_add_ms(now, ws->retry_delay_ms);
}

static void watch_init(struct watch_state *ws, int inotify_fd,
		       const char *profile, const char *ac, const char *ac_alt)
{
	*ws = (struct watch_state){
		.fd = inotify_fd,
		.entries = {
			{
				.path = profile,
				.label = "inotify_add_watch profile_path",
				.wd = -1,
				.retry = true,
				.optional = false,
				.was_attached = false,
			},
			{
				.path = ac,
				.label = "inotify_add_watch ac_path",
				.wd = -1,
				.retry = false,
				.optional = false,
				.was_attached = false,
			},
			/*
			 * Not all systems expose ADP0; get_powerstate() falls
			 * back to the ACAD path (ac_path_alt), so watch it too.
			 * ENOENT is expected on systems where the primary path
			 * exists.
			 */
			{
				.path = ac_alt,
				.label = "inotify_add_watch ac_path_alt",
				.wd = -1,
				.retry = false,
				.optional = true,
				.was_attached = false,
			},
		},
		.count = 3,
	};

	for (size_t i = 0; i < ws->count; i++) {
		struct watch_entry *e = &ws->entries[i];
		if (e->path == NULL) {
			e->retry = false;
			continue;
		}
		e->wd = inotify_add_watch(ws->fd, e->path, IN_MODIFY);
		if (e->wd >= 0) {
			e->retry = false;
			e->was_attached = true;
		} else if (!e->optional || errno != ENOENT) {
			perror(e->label);
		}
	}

	if (watch_has_pending_retries(ws))
		watch_schedule_retry(ws, true);
}

static bool watch_try_reattach(struct watch_state *ws, bool reset_backoff)
{
	bool reattached = false;

	for (size_t i = 0; i < ws->count; i++) {
		struct watch_entry *e = &ws->entries[i];
		if (!e->retry || e->path == NULL)
			continue;

		int wd = inotify_add_watch(ws->fd, e->path, IN_MODIFY);
		if (wd >= 0) {
			e->wd = wd;
			e->retry = false;
			printf("watch %s for %s\n",
			       e->was_attached ? "re-attached" : "attached",
			       e->path);
			e->was_attached = true;
			reattached = true;
		}
	}

	if (watch_has_pending_retries(ws))
		watch_schedule_retry(ws, reset_backoff);
	else
		ws->retry_delay_ms = 0;

	return reattached;
}

static struct timeval *watch_select_timeout(struct watch_state *ws,
					    struct timeval *tv,
					    bool *reattached)
{
	*reattached = false;
	if (!watch_has_pending_retries(ws))
		return NULL;

	struct timespec now = { 0 };
	if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
		*tv = (struct timeval){
			.tv_sec = WATCH_RETRY_MAX_MS / 1000,
			.tv_usec = (WATCH_RETRY_MAX_MS % 1000) * 1000,
		};
		return tv;
	}

	if (timespec_ge(now, ws->next_retry)) {
		*reattached = watch_try_reattach(ws, false);
		if (!watch_has_pending_retries(ws))
			return NULL;
		if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
			now = ws->next_retry;
	}

	*tv = timespec_remaining_tv(now, ws->next_retry);
	return tv;
}

static bool watch_process_events(struct watch_state *ws, const char *buf,
				 ssize_t length)
{
	bool trigger = false;
	bool lost_watch = false;

	const char *p = buf;
	while (buf + length - p >= (ssize_t)sizeof(struct inotify_event)) {
		const struct inotify_event *event =
			(const struct inotify_event *)p;
		size_t remaining = (size_t)(buf + length - p) -
				   sizeof(struct inotify_event);
		if (event->len > remaining)
			break;

		if (event->mask & IN_MODIFY) {
			pretty("power-state/power-profile change");
			trigger = true;
		}

		if (event->mask & IN_IGNORED) {
			for (size_t i = 0; i < ws->count; i++) {
				struct watch_entry *e = &ws->entries[i];
				if (e->wd >= 0 && event->wd == e->wd) {
					e->wd = -1;
					e->retry = true;
					lost_watch = true;
					printf("watch removed for %s, will re-attach\n",
					       e->path);
					break;
				}
			}
		}

		if (event->mask & IN_Q_OVERFLOW) {
			/*
			 * An overflow may have dropped an IN_IGNORED or
			 * IN_MODIFY event.  Re-verify every active watch;
			 * inotify_add_watch() returns the existing wd when
			 * unchanged, or a new wd if the file was replaced.
			 */
			trigger = true;
			for (size_t i = 0; i < ws->count; i++) {
				struct watch_entry *e = &ws->entries[i];
				if (e->wd < 0 || e->path == NULL)
					continue;
				int wd = inotify_add_watch(ws->fd, e->path,
							   IN_MODIFY);
				if (wd >= 0) {
					if (wd != e->wd) {
						e->wd = wd;
						printf("watch re-attached for %s\n",
						       e->path);
					}
				} else {
					e->wd = -1;
					e->retry = true;
					lost_watch = true;
					printf("watch removed for %s, will re-attach\n",
					       e->path);
				}
			}
		}

		p += sizeof(struct inotify_event) + event->len;
	}

	if (lost_watch && watch_try_reattach(ws, true))
		trigger = true;

	return trigger;
}

int main(void)
{
	// refuse to run when another instance is already listening, so we
	// never unlink a live daemon's socket
	struct sockaddr_un probe_addr = {
		.sun_family = AF_UNIX,
	};
	if (snprintf(probe_addr.sun_path, sizeof(probe_addr.sun_path), "%s",
		     socket_path) >= (int)sizeof(probe_addr.sun_path)) {
		fprintf(stderr, "socket path too long\n");
		return 1;
	}
	auto_fd probe_fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (probe_fd != -1 && connect(probe_fd, (struct sockaddr *)&probe_addr,
				      sizeof(probe_addr)) == 0) {
		fprintf(stderr,
			"another legiond instance is already running\n");
		return 1;
	}

	// remove socket before create it
	clear_socket();

	reload_config();

	// calculate delay
	delay_s_default = (long)default_delay;
	delay_ns_default =
		(long)((default_delay - delay_s_default) * 1'000'000'000);

	// not blocking output
	setbuf(stdout, NULL);

	// init timer
	struct sigevent sev = {
		.sigev_notify = SIGEV_THREAD,
		.sigev_notify_function = timer_handler,
		.sigev_value = { .sival_ptr = &timerid },
		.sigev_notify_attributes = NULL,
	};

	if (timer_create(CLOCK_REALTIME, &sev, &timerid) == -1) {
		perror("timer_create");
		return 1;
	}

	if (atexit(cleanup_socket) != 0) {
		fprintf(stderr, "failed to register socket cleanup\n");
		return 1;
	}

	// init socket
	server_fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (server_fd == -1) {
		perror("socket");
		return 1;
	}

	struct sockaddr_un addr = {
		.sun_family = AF_UNIX,
	};
	if (snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", socket_path) >=
	    (int)sizeof(addr.sun_path)) {
		fprintf(stderr, "socket path too long\n");
		return 1;
	}

	if (bind(server_fd, (struct sockaddr *)&addr, sizeof(addr)) == -1) {
		return 1;
	}

	if (listen(server_fd, 5) == -1) {
		perror("listen");
		return 1;
	}

	// run fancurve-set on startup
	if (set_timer(delay_s_default, delay_ns_default) == -1)
		return 1;

	// self-pipe to wake the select loop from the signal handler
	if (pipe(signal_pipe) == -1) {
		perror("pipe");
		return 1;
	}
	for (int i = 0; i < 2; i++) {
		int flags = fcntl(signal_pipe[i], F_GETFL, 0);
		if (flags == -1 ||
		    fcntl(signal_pipe[i], F_SETFL, flags | O_NONBLOCK) == -1) {
			perror("fcntl");
			return 1;
		}
	}

	// setup SIGTERM handler
	struct sigaction action = {
		.sa_handler = term_handler,
	};
	sigaction(SIGTERM, &action, NULL);

	// inotify power-state/power-profile watcher
	auto_fd inotify_fd = inotify_init();
	if (inotify_fd == -1) {
		perror("inotify_init");
		return 1;
	}
	char resolved_profile[PATH_MAX];
	const char *watched_profile =
		resolve_profile_path(resolved_profile, sizeof(resolved_profile));
	struct watch_state watches;
	watch_init(&watches, inotify_fd, watched_profile, ac_path, ac_path_alt);

	auto_free char *buffer = malloc(BUF_LEN);
	if (buffer == NULL) {
		perror("malloc");
		return 1;
	}

	// listen
	while (!terminate_requested) {
		bool reattached = false;
		struct timeval tv;
		struct timeval *timeout =
			watch_select_timeout(&watches, &tv, &reattached);
		if (reattached)
			set_timer(3, 0);

		fd_set readfds;
		FD_ZERO(&readfds);
		FD_SET(server_fd, &readfds);
		FD_SET(inotify_fd, &readfds);
		FD_SET(signal_pipe[0], &readfds);

		int maxfd = max_fd(server_fd, inotify_fd);
		maxfd = max_fd(maxfd, signal_pipe[0]);

		int ready = select(maxfd + 1, &readfds, NULL, NULL, timeout);
		if (ready == -1) {
			if (terminate_requested || errno == EINTR)
				continue;
			perror("select");
			break;
		}
		if (ready == 0)
			continue;

		if (FD_ISSET(signal_pipe[0], &readfds)) {
			char discard[64];
			while (read(signal_pipe[0], discard, sizeof(discard)) >
			       0) {
			}
			break;
		}

		if (FD_ISSET(server_fd, &readfds)) {
			auto_fd client_fd = accept(server_fd, NULL, NULL);
			if (client_fd == -1)
				continue;

			if (!is_root_peer(client_fd)) {
				printf("ignoring request from unprivileged client\n");
				continue;
			}

			LEGIOND_REQUEST request = { 0 };
			if (recv_request(client_fd, &request) != 0) {
				printf("ignoring malformed request\n");
				continue;
			}
			if (request.magic != protocol_magic) {
				printf("ignoring request with bad magic\n");
				continue;
			}

			printf("cmd: %s received\n", cmd_name(request.cmd));
			handle_command(&request);
		}

		if (FD_ISSET(inotify_fd, &readfds)) {
			ssize_t length = read(inotify_fd, buffer, BUF_LEN);
			if (length <= 0)
				continue;

			if (watch_process_events(&watches, buffer, length)) {
				// as we used to use A3 in acpid cfg
				set_timer(3, 0);
			}
		}
	}
}
