#include "parseconf.h"
#include <ini.h>
#include <stdio.h>
#include <string.h>

#define MATCH(s, n) (strcmp(section, s) == 0 && strcmp(name, n) == 0)

static int mode_index(char mode)
{
	static const char modes[] = { 'q', 'b', 'p', 'e' };

	for (size_t i = 0; i < sizeof(modes); i++) {
		if (modes[i] == mode)
			return (int)i;
	}
	return -1;
}

/* ac_{q,b,p,e}_pl = two comma-separated numbers (PL1,PL2 in watts) */
static bool parse_ac_pl_key(LEGIOND_CONFIG *pconfig, const char *name,
			    const char *value)
{
	char extra;
	unsigned int a, b;

	if (strlen(name) != 7 || strncmp(name, "ac_", 3) != 0 ||
	    strcmp(name + 4, "_pl") != 0)
		return false;
	int idx = mode_index(name[3]);

	if (idx < 0)
		return false;
	if (sscanf(value, " %u , %u %c", &a, &b, &extra) != 2 || a == 0 ||
	    b == 0) {
		fprintf(stderr,
			"[cpu_powerlimit] %s needs two positive numbers\n",
			name);
		return true;
	}
	pconfig->powerlimit_ac_pl[idx][0] = a;
	pconfig->powerlimit_ac_pl[idx][1] = b;
	return true;
}

/*
 * double_ac_{q,b,p,e}_pl   = two comma-separated numbers (PL1,PL2)
 * double_ac_{q,b,p,e}_temp = one or two comma-separated numbers (deg C)
 */
static bool parse_double_key(LEGIOND_CONFIG *pconfig, const char *name,
			     const char *value)
{
	char extra;
	unsigned int a, b;

	if (strncmp(name, "double_ac_", 10) != 0 || name[10] == '\0' ||
	    name[11] != '_')
		return false;
	int idx = mode_index(name[10]);
	const char *kind = name + 12;

	if (idx < 0)
		return false;
	if (strcmp(kind, "pl") == 0) {
		if (sscanf(value, " %u , %u %c", &a, &b, &extra) != 2 ||
		    a == 0 || b == 0) {
			fprintf(stderr,
				"[cpu_powerlimit] %s needs two positive numbers\n",
				name);
			return true;
		}
		pconfig->powerlimit_double_pl[idx][0] = a;
		pconfig->powerlimit_double_pl[idx][1] = b;
		return true;
	}
	if (strcmp(kind, "temp") == 0) {
		if (strchr(value, ',') != NULL) {
			if (sscanf(value, " %u , %u %c", &a, &b, &extra) != 2 ||
			    a == 0 || b == 0) {
				fprintf(stderr,
					"[cpu_powerlimit] %s needs one or two "
					"positive numbers\n",
					name);
				return true;
			}
			pconfig->powerlimit_double_temp[idx][0] = a;
			pconfig->powerlimit_double_temp[idx][1] = b;
		} else {
			if (sscanf(value, " %u %c", &a, &extra) != 1 ||
			    a == 0) {
				fprintf(stderr,
					"[cpu_powerlimit] %s needs one or two "
					"positive numbers\n",
					name);
				return true;
			}
			pconfig->powerlimit_double_temp[idx][0] = a;
			pconfig->powerlimit_double_temp[idx][1] = 0;
		}
		return true;
	}
	return false;
}

static void parse_double_sensors(LEGIOND_CONFIG *pconfig, const char *value)
{
	char s0[32] = "", s1[32] = "", extra;

	pconfig->powerlimit_double_sensor[0][0] = '\0';
	pconfig->powerlimit_double_sensor[1][0] = '\0';
	if (strchr(value, ',') != NULL) {
		if (sscanf(value, " %31[^, \t] , %31[^, \t] %c", s0, s1,
			   &extra) != 2) {
			fprintf(stderr,
				"[cpu_powerlimit] double_sensors needs one or "
				"two thermal zone types, e.g. SEN3 or SEN3,SEN4\n");
			return;
		}
		snprintf(pconfig->powerlimit_double_sensor[0],
			 sizeof(pconfig->powerlimit_double_sensor[0]), "%s",
			 s0);
		snprintf(pconfig->powerlimit_double_sensor[1],
			 sizeof(pconfig->powerlimit_double_sensor[1]), "%s",
			 s1);
	} else {
		if (sscanf(value, " %31[^, \t] %c", s0, &extra) != 1) {
			fprintf(stderr,
				"[cpu_powerlimit] double_sensors needs one or "
				"two thermal zone types, e.g. SEN3 or SEN3,SEN4\n");
			return;
		}
		snprintf(pconfig->powerlimit_double_sensor[0],
			 sizeof(pconfig->powerlimit_double_sensor[0]), "%s",
			 s0);
	}
}

static int handler(void *user, const char *section, const char *name,
		   const char *value)
{
	LEGIOND_CONFIG *pconfig = (LEGIOND_CONFIG *)user;
	command *ptr_cmd = NULL;

	if (MATCH("main", "cpu_control")) {
		pconfig->cpu_control = strcmp(value, "true") == 0;
	} else if (MATCH("main", "gpu_control")) {
		ptr_cmd = &pconfig->gpu_control;
	} else if (MATCH("main", "nvidia_smi_path")) {
		ptr_cmd = &pconfig->nvidia_smi_path;
	} else if (MATCH("main", "rocm_smi_path")) {
		ptr_cmd = &pconfig->rocm_smi_path;
	} else if (MATCH("main", "fan_control")) {
		pconfig->fan_control = strcmp(value, "true") == 0;
	} else if (MATCH("main", "cpu_powerlimit_sync")) {
		pconfig->cpu_powerlimit_sync = strcmp(value, "true") == 0;
	} else if (MATCH("cpu_powerlimit", "bat_pl1")) {
		if (sscanf(value, "%u", &pconfig->powerlimit_bat_pl1) != 1)
			pconfig->powerlimit_bat_pl1 = 0;
	} else if (MATCH("cpu_powerlimit", "bat_pl2")) {
		if (sscanf(value, "%u", &pconfig->powerlimit_bat_pl2) != 1)
			pconfig->powerlimit_bat_pl2 = 0;
	} else if (MATCH("cpu_powerlimit", "double_sensors")) {
		parse_double_sensors(pconfig, value);
	} else if (MATCH("cpu_powerlimit", "double_hysteresis")) {
		if (sscanf(value, "%u",
			   &pconfig->powerlimit_double_hysteresis) != 1)
			pconfig->powerlimit_double_hysteresis = 3;
	} else if (strcmp(section, "cpu_powerlimit") == 0 &&
		   (parse_ac_pl_key(pconfig, name, value) ||
		    parse_double_key(pconfig, name, value))) {
		/* ac_{q,b,p,e}_pl and double_ac_{q,b,p,e}_{pl,temp} */
	} else if (MATCH("gpu_control", "tdp_ac_q")) {
		ptr_cmd = &pconfig->gpu_tdp_ac_q;
	} else if (MATCH("gpu_control", "tdp_bat_q")) {
		ptr_cmd = &pconfig->gpu_tdp_bat_q;
	} else if (MATCH("gpu_control", "tdp_ac_b")) {
		ptr_cmd = &pconfig->gpu_tdp_ac_b;
	} else if (MATCH("gpu_control", "tdp_bat_b")) {
		ptr_cmd = &pconfig->gpu_tdp_bat_b;
	} else if (MATCH("gpu_control", "tdp_ac_bp")) {
		ptr_cmd = &pconfig->gpu_tdp_ac_bp;
	} else if (MATCH("gpu_control", "tdp_bat_bp")) {
		ptr_cmd = &pconfig->gpu_tdp_bat_bp;
	} else if (MATCH("gpu_control", "tdp_ac_p")) {
		ptr_cmd = &pconfig->gpu_tdp_ac_p;
	} else if (MATCH("gpu_control", "tdp_bat_p")) {
		ptr_cmd = &pconfig->gpu_tdp_bat_p;
	} else if (MATCH("gpu_control", "tdp_ac_e")) {
		ptr_cmd = &pconfig->gpu_tdp_ac_e;
	} else if (MATCH("gpu_control", "tdp_bat_e")) {
		ptr_cmd = &pconfig->gpu_tdp_bat_e;
	} else if (MATCH("cpu_control", "bat_q")) {
		ptr_cmd = &pconfig->cpu_bat_q;
	} else if (MATCH("cpu_control", "ac_q")) {
		ptr_cmd = &pconfig->cpu_ac_q;
	} else if (MATCH("cpu_control", "bat_b")) {
		ptr_cmd = &pconfig->cpu_bat_b;
	} else if (MATCH("cpu_control", "ac_b")) {
		ptr_cmd = &pconfig->cpu_ac_b;
	} else if (MATCH("cpu_control", "bat_bp")) {
		ptr_cmd = &pconfig->cpu_bat_bp;
	} else if (MATCH("cpu_control", "ac_bp")) {
		ptr_cmd = &pconfig->cpu_ac_bp;
	} else if (MATCH("cpu_control", "ac_p")) {
		ptr_cmd = &pconfig->cpu_ac_p;
	} else if (MATCH("cpu_control", "bat_p")) {
		ptr_cmd = &pconfig->cpu_bat_p;
	} else if (MATCH("cpu_control", "ac_e")) {
		ptr_cmd = &pconfig->cpu_ac_e;
	} else if (MATCH("cpu_control", "bat_e")) {
		ptr_cmd = &pconfig->cpu_bat_e;
	} else {
		/*
		 * Returning 0 aborts the whole parse, so a single typo
		 * would silently drop every later key.  Warn and continue.
		 */
		fprintf(stderr, "unknown config key [%s] %s, ignoring\n",
			section, name);
		return 1;
	}

	if (ptr_cmd) {
		int written = snprintf(*ptr_cmd, sizeof(*ptr_cmd), "%s", value);
		if (written < 0 || (size_t)written >= sizeof(*ptr_cmd)) {
			fprintf(stderr,
				"config value for [%s] %s too long, ignoring\n",
				section, name);
			(*ptr_cmd)[0] = '\0';
		}
	}

	return 1;
}

int parseconf(LEGIOND_CONFIG *config)
{
	LEGIOND_CONFIG parsed = { 0 };

	parsed.powerlimit_double_hysteresis = 3;

	/* default GPU tool paths, overridable via config */
	snprintf(parsed.nvidia_smi_path, sizeof(parsed.nvidia_smi_path), "%s",
		 "/opt/bin/nvidia-smi");
	snprintf(parsed.rocm_smi_path, sizeof(parsed.rocm_smi_path), "%s",
		 "/opt/bin/rocm-smi");

	/*
	 * Parse into a scratch copy and publish it only on success.
	 * libinih keeps going after the first bad line, and the caller
	 * re-parses on every timer tick, so writing straight into *config
	 * would let a half-written legiond.ini zero fan_control and
	 * cpu_control and silently switch fan curve control off.
	 */
	if (ini_parse(config_path, handler, &parsed)) {
		fprintf(stderr, "Unable to parse config\n");
		return 1;
	}

	*config = parsed;
	return 0;
}
