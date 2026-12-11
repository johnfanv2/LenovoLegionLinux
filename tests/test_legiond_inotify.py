"""Exercise legiond's inotify watch recovery against real Linux inotify.

Compiles the real extra/service/legiond/legiond.c with stubbed hardware hooks
(same pattern as tests/test_legiond_command_state.py) and drives watch_init(),
watch_process_events(), and watch_select_timeout() with temporary files to
simulate legion_laptop unloads/reloads where /sys/firmware/acpi/platform_profile
is deleted (sending IN_IGNORED) and recreated with a new inode.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

LEGIOND_DIR = Path(__file__).resolve().parents[1] / "extra/service/legiond"

HARNESS = r"""
#define WATCH_RETRY_INITIAL_MS 10L
#define WATCH_RETRY_MAX_MS 40L
#define main legiond_unused_main
#define reload_config legiond_unused_reload_config
#include "legiond.c"
#undef main
#undef reload_config

#include <stdio.h>
#include <sys/stat.h>

/* Stub out every hardware/config path so nothing touches the real system. */
int set_all(POWER_STATE s, LEGIOND_CONFIG *c) { (void)s; (void)c; return 0; }
int set_cpu(POWER_STATE s, LEGIOND_CONFIG *c) { (void)s; (void)c; return 0; }
int set_fancurve(POWER_STATE s, LEGIOND_CONFIG *c) { (void)s; (void)c; return 0; }
int set_gpu(POWER_STATE s, LEGIOND_CONFIG *c) { (void)s; (void)c; return 0; }
int set_cpu_powerlimit(POWER_STATE s, LEGIOND_CONFIG *c) { (void)s; (void)c; return 0; }
POWER_STATE get_powerstate(void) { return P_AC_B; }
void pretty(const char *msg) { (void)msg; }
static void reload_config(void) { }
int parseconf(LEGIOND_CONFIG *conf) { (void)conf; return 0; }

static void write_file(const char *path, const char *content)
{
	FILE *fp = fopen(path, "w");
	if (!fp) {
		perror("fopen");
		exit(1);
	}
	fputs(content, fp);
	fclose(fp);
}

static bool drain_inotify(struct watch_state *ws, int timeout_ms, bool *got_event)
{
	*got_event = false;
	struct pollfd pfd = { .fd = ws->fd, .events = POLLIN };
	int ready = poll(&pfd, 1, timeout_ms);
	if (ready <= 0)
		return false;

	char buf[BUF_LEN];
	ssize_t n = read(ws->fd, buf, sizeof(buf));
	if (n <= 0)
		return false;

	*got_event = true;
	return watch_process_events(ws, buf, n);
}

static bool wait_for_reattach(struct watch_state *ws, int max_steps)
{
	for (int i = 0; i < max_steps; i++) {
		bool reattached = false;
		struct timeval tv;
		struct timeval *timeout = watch_select_timeout(ws, &tv, &reattached);
		if (reattached)
			return true;
		if (timeout == NULL)
			return false;

		fd_set readfds;
		FD_ZERO(&readfds);
		FD_SET(ws->fd, &readfds);
		int ready = select(ws->fd + 1, &readfds, NULL, NULL, timeout);
		if (ready > 0 && FD_ISSET(ws->fd, &readfds)) {
			char buf[BUF_LEN];
			ssize_t n = read(ws->fd, buf, sizeof(buf));
			if (n > 0 && watch_process_events(ws, buf, n))
				return true;
		}
	}
	return false;
}

static void sleep_ms(long ms)
{
	struct timespec ts = {
		.tv_sec = ms / 1000,
		.tv_nsec = (ms % 1000) * 1'000'000L,
	};
	nanosleep(&ts, NULL);
}

int main(int argc, char **argv)
{
	if (argc != 2) {
		fprintf(stderr, "usage: %s <tmpdir>\n", argv[0]);
		return 2;
	}

	const char *dir = argv[1];
	char prof[PATH_MAX];
	char ac[PATH_MAX];
	char ac_alt[PATH_MAX];
	snprintf(prof, sizeof(prof), "%s/platform_profile", dir);
	snprintf(ac, sizeof(ac), "%s/ac_online", dir);
	snprintf(ac_alt, sizeof(ac_alt), "%s/ac_alt_online", dir);

	/* 1. Steady state: profile + primary AC exist, alt AC missing. */
	write_file(prof, "balanced\n");
	write_file(ac, "1\n");

	auto_fd ifd = inotify_init();
	if (ifd == -1) {
		perror("inotify_init");
		return 1;
	}

	struct watch_state ws;
	watch_init(&ws, ifd, prof, ac, ac_alt);

	bool reattached = false;
	struct timeval tv;
	struct timeval *t0 = watch_select_timeout(&ws, &tv, &reattached);
	printf("steady_timeout_null=%s\n", t0 == NULL ? "true" : "false");

	/* Baseline modify triggers before any reload. */
	write_file(prof, "performance\n");
	bool got = false;
	bool trig = drain_inotify(&ws, 200, &got);
	printf("baseline_modify=%s\n", (got && trig) ? "true" : "false");

	/* 2. Instant reload: unlink and recreate before processing IN_IGNORED. */
	int wd_before_instant = ws.entries[0].wd;
	unlink(prof);
	write_file(prof, "balanced\n");
	trig = drain_inotify(&ws, 200, &got);
	int wd_after_instant = ws.entries[0].wd;
	struct timeval *t_after_instant = watch_select_timeout(&ws, &tv, &reattached);
	printf("instant_reload_reattached=%s\n",
	       (got && trig && wd_after_instant >= 0 &&
		wd_after_instant != wd_before_instant && t_after_instant == NULL)
		       ? "true"
		       : "false");

	write_file(prof, "performance\n");
	trig = drain_inotify(&ws, 200, &got);
	printf("modify_after_instant_reload=%s\n",
	       (got && trig) ? "true" : "false");

	/* 3. Delayed reload: file stays absent across multiple backoff retries. */
	unlink(prof);
	trig = drain_inotify(&ws, 200, &got);
	printf("delayed_unload_no_spurious_trigger=%s\n",
	       (got && !trig && ws.entries[0].wd == -1 && ws.entries[0].retry)
		       ? "true"
		       : "false");

	long delay1 = ws.retry_delay_ms;
	/* Wait past initial retry while file is still absent -> backoff grows. */
	sleep_ms(WATCH_RETRY_INITIAL_MS + 5);
	struct timeval *t_retry1 = watch_select_timeout(&ws, &tv, &reattached);
	long delay2 = ws.retry_delay_ms;
	/* Wait through several more retries so backoff reaches the cap. */
	for (int i = 0; i < 4; i++) {
		sleep_ms(ws.retry_delay_ms + 5);
		watch_select_timeout(&ws, &tv, &reattached);
	}
	long delay_capped = ws.retry_delay_ms;
	printf("backoff_grows_and_caps=%s\n",
	       (t_retry1 != NULL && !reattached && delay1 == WATCH_RETRY_INITIAL_MS &&
		delay2 == WATCH_RETRY_INITIAL_MS * 2 &&
		delay_capped == WATCH_RETRY_MAX_MS)
		       ? "true"
		       : "false");

	/* Module loads again: recreate file and let the select loop recover. */
	write_file(prof, "quiet\n");
	bool recovered = wait_for_reattach(&ws, 20);
	struct timeval *t_after_delayed = watch_select_timeout(&ws, &tv, &reattached);
	printf("delayed_reload_recovered=%s\n",
	       (recovered && ws.entries[0].wd >= 0 && !ws.entries[0].retry &&
		t_after_delayed == NULL)
		       ? "true"
		       : "false");

	write_file(prof, "performance\n");
	trig = drain_inotify(&ws, 200, &got);
	printf("modify_after_delayed_reload=%s\n",
	       (got && trig) ? "true" : "false");

	/* 4. Multiple consecutive reloads keep recovering. */
	bool multi_ok = true;
	for (int round = 0; round < 3; round++) {
		unlink(prof);
		drain_inotify(&ws, 200, &got);
		write_file(prof, "balanced\n");
		if (!wait_for_reattach(&ws, 20)) {
			multi_ok = false;
			break;
		}
		write_file(prof, "performance\n");
		if (!drain_inotify(&ws, 200, &got) || !got) {
			multi_ok = false;
			break;
		}
	}
	printf("multi_reload_ok=%s\n", multi_ok ? "true" : "false");

	/* 5. Active AC watch also recovers if removed and recreated. */
	unlink(ac);
	drain_inotify(&ws, 200, &got);
	write_file(ac, "0\n");
	bool ac_recovered = wait_for_reattach(&ws, 20);
	write_file(ac, "1\n");
	trig = drain_inotify(&ws, 200, &got);
	printf("ac_reload_recovered=%s\n",
	       (ac_recovered && got && trig) ? "true" : "false");

	/* 6. Synthetic IN_Q_OVERFLOW does not confuse unwatched entries (wd == -1)
	 *    and detects a missing watched file. */
	unlink(prof);
	/* Discard the real IN_IGNORED first only after testing overflow on a
	 * freshly-initialized state where profile was removed while unmonitored. */
	auto_fd ifd_ovf = inotify_init();
	write_file(prof, "balanced\n");
	struct watch_state ws_ovf;
	watch_init(&ws_ovf, ifd_ovf, prof, ac, ac_alt);
	/* Simulate IN_Q_OVERFLOW with wd = -1 while ac_alt has wd == -1. */
	struct inotify_event ovf = {
		.wd = -1,
		.mask = IN_Q_OVERFLOW,
		.cookie = 0,
		.len = 0,
	};
	bool ovf_trig = watch_process_events(&ws_ovf, (const char *)&ovf, sizeof(ovf));
	printf("overflow_keeps_optional_unwatched=%s\n",
	       (ovf_trig && ws_ovf.entries[0].wd >= 0 &&
		ws_ovf.entries[2].wd == -1 && !ws_ovf.entries[2].retry)
		       ? "true"
		       : "false");

	/* 7. Late module load at startup: profile missing when watch_init runs. */
	unlink(prof);
	unlink(ac);
	write_file(ac_alt, "1\n");
	auto_fd ifd_late = inotify_init();
	struct watch_state ws_late;
	watch_init(&ws_late, ifd_late, prof, ac, ac_alt);

	struct timeval *t_late = watch_select_timeout(&ws_late, &tv, &reattached);
	bool late_pending_only_profile =
		(t_late != NULL && ws_late.entries[0].retry &&
		 !ws_late.entries[1].retry && !ws_late.entries[2].retry &&
		 ws_late.entries[2].wd >= 0);

	write_file(prof, "balanced\n");
	bool late_attached = wait_for_reattach(&ws_late, 20);
	struct timeval *t_late_done = watch_select_timeout(&ws_late, &tv, &reattached);
	write_file(prof, "performance\n");
	trig = drain_inotify(&ws_late, 200, &got);
	printf("late_startup_attaches=%s\n",
	       (late_pending_only_profile && late_attached &&
		t_late_done == NULL && got && trig)
		       ? "true"
		       : "false");

	return 0;
}
"""


def read_fields(output):
    """Parse key=value lines from the harness output."""
    fields = {}
    for line in output.splitlines():
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if value in ("true", "false"):
            fields[key] = value == "true"
        elif value.lstrip("-").isdigit():
            fields[key] = int(value)
    return fields


@unittest.skipIf(shutil.which("gcc") is None, "gcc is required to build the harness")
class InotifyWatchRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fields = read_fields(cls.run_harness())

    @staticmethod
    def run_harness():
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "harness.c"
            source.write_text(HARNESS, encoding="utf-8")
            binary = Path(tmp) / "harness"
            watch_dir = Path(tmp) / "sysfs"
            watch_dir.mkdir()
            build = subprocess.run(
                [
                    "gcc",
                    "-std=gnu2x",
                    "-Wall",
                    "-Wextra",
                    f"-I{LEGIOND_DIR}",
                    "-o",
                    str(binary),
                    str(source),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if build.returncode != 0:
                raise AssertionError(f"harness did not build:\n{build.stderr}")
            run = subprocess.run(
                [str(binary), str(watch_dir)],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            return run.stdout

    def test_steady_state_blocks_without_polling(self):
        self.assertTrue(self.fields["steady_timeout_null"])
        self.assertTrue(self.fields["baseline_modify"])

    def test_instant_reload_reattaches_immediately_and_receives_events(self):
        self.assertTrue(self.fields["instant_reload_reattached"])
        self.assertTrue(self.fields["modify_after_instant_reload"])

    def test_delayed_reload_backs_off_and_recovers(self):
        self.assertTrue(self.fields["delayed_unload_no_spurious_trigger"])
        self.assertTrue(self.fields["backoff_grows_and_caps"])
        self.assertTrue(self.fields["delayed_reload_recovered"])
        self.assertTrue(self.fields["modify_after_delayed_reload"])

    def test_multiple_consecutive_reloads_recover(self):
        self.assertTrue(self.fields["multi_reload_ok"])

    def test_active_ac_watch_recovers_after_removal(self):
        self.assertTrue(self.fields["ac_reload_recovered"])

    def test_queue_overflow_does_not_enable_optional_absent_watches(self):
        self.assertTrue(self.fields["overflow_keeps_optional_unwatched"])

    def test_late_profile_creation_at_startup_attaches_and_stops_polling(self):
        self.assertTrue(self.fields["late_startup_attaches"])


if __name__ == "__main__":
    unittest.main()
