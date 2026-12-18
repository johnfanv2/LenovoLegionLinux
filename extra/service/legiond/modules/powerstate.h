#ifndef POWERSTATE_H_
#define POWERSTATE_H_

#include <glob.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef enum _POWER_STATE {
	P_AC_Q = 0,
	P_BAT_Q = 1,
	P_AC_B = 2,
	P_BAT_B = 3,
	P_AC_BP = 4,
	P_BAT_BP = 5,
	P_AC_P = 6,
	P_BAT_P = 7,
	P_AC_E = 8,
	P_BAT_E = 9,
} POWER_STATE;

#define P_ERROR_PROFILE -1
#define P_ERROR_AC -2

#ifndef ac_path
#define ac_path "/sys/class/power_supply/ADP0/online"
#endif
#ifndef ac_path_alt
#define ac_path_alt "/sys/class/power_supply/ACAD/online"
#endif
#ifndef profile_path
#define profile_path "/sys/firmware/acpi/platform_profile"
#endif
#ifndef profile_class_dir
#define profile_class_dir "/sys/class/platform-profile"
#endif

/*
 * Pick the active platform_profile sysfs file, preferring mainline
 * lenovo-wmi-gamezone, then legion_laptop's lenovo-legion provider, then any
 * other class provider, and finally the legacy /sys/firmware/acpi path.
 */
static inline const char *resolve_profile_path_from(const char *class_dir,
						    const char *fallback,
						    char *buf, size_t len)
{
	if (buf == NULL || len == 0)
		return fallback;

	char pattern[PATH_MAX];
	char first_candidate[PATH_MAX] = "";
	char legion_candidate[PATH_MAX] = "";
	glob_t matches = { 0 };

	if (class_dir != NULL &&
	    snprintf(pattern, sizeof(pattern), "%s/platform-profile-*",
		     class_dir) < (int)sizeof(pattern) &&
	    glob(pattern, 0, NULL, &matches) == 0) {
		for (size_t i = 0; i < matches.gl_pathc; i++) {
			char cand[PATH_MAX];
			char name_file[PATH_MAX];
			char name[64] = "";

			if (snprintf(cand, sizeof(cand), "%s/profile",
				     matches.gl_pathv[i]) >= (int)sizeof(cand))
				continue;
			if (access(cand, R_OK) != 0)
				continue;
			if (first_candidate[0] == '\0')
				snprintf(first_candidate,
					 sizeof(first_candidate), "%s", cand);

			if (snprintf(name_file, sizeof(name_file), "%s/name",
				     matches.gl_pathv[i]) <
			    (int)sizeof(name_file)) {
				FILE *fp = fopen(name_file, "r");
				if (fp != NULL) {
					if (fgets(name, sizeof(name), fp) !=
					    NULL)
						name[strcspn(name, "\r\n")] =
							'\0';
					fclose(fp);
				}
			}

			if (strcmp(name, "lenovo-wmi-gamezone") == 0) {
				snprintf(buf, len, "%s", cand);
				globfree(&matches);
				return buf;
			}
			if (strcmp(name, "lenovo-legion") == 0 &&
			    legion_candidate[0] == '\0')
				snprintf(legion_candidate,
					 sizeof(legion_candidate), "%s", cand);
		}
		globfree(&matches);
	}

	if (legion_candidate[0] != '\0') {
		snprintf(buf, len, "%s", legion_candidate);
		return buf;
	}
	if (first_candidate[0] != '\0') {
		snprintf(buf, len, "%s", first_candidate);
		return buf;
	}

	snprintf(buf, len, "%s", fallback);
	return buf;
}

static inline const char *resolve_profile_path(char *buf, size_t len)
{
	return resolve_profile_path_from(profile_class_dir, profile_path, buf,
					 len);
}

[[nodiscard]] POWER_STATE get_powerstate(void);

#endif // POWERSTATE_H_
