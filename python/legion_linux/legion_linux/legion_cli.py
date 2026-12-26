#!/usr/bin/env python3
# PYTHON_ARGCOMPLETE_OK
# pylint: disable=wrong-import-order
try:
    import argcomplete
except ImportError:
    argcomplete = None
import argparse
import json
import logging
import signal
import subprocess
import sys
import os

# Make it possible to run without installation
# pylint: disable=wrong-import-position
sys.path.insert(0, os.path.dirname(__file__) + "/..")
import legion_linux.legion
from legion_linux.graphics import BootDefault, GraphicsMode, LiveSwitchBlocked, LiveSwitchIncomplete, Mode
from legion_linux.graphics_boot import BootSupportAction
from legion_linux.legion import LegionModelFacade

logging.basicConfig()
log = logging.getLogger(legion_linux.legion.__name__)
loglevels = ["NOTSET", "DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"]
# will be set in main to user defined level after parsing
log.setLevel("ERROR")

# Exit codes. These have to stay within 0-255: a process exit status is a
# single unsigned byte, so a negative value is truncated by the kernel and
# reaches the shell as some unrelated number (-10 became 246, -1 became
# 255, -2 became 254). Anything checking "rc != 0" is unaffected; only
# callers that inspect the specific value would notice a change.
EXIT_OK = 0
# the base class does not implement the action
EXIT_NOT_IMPLEMENTED = 1
# the feature is missing, most often because the kernel module is not loaded
EXIT_FEATURE_UNAVAILABLE = 2
# a named feature does not exist
EXIT_FEATURE_NOT_FOUND = 3


class CLIFeatureCommand:
    def __init__(self, name: str, parser_subcommands, cmd_group: list, writeable: bool = True):
        self.name = name
        self.model = None
        status_parser = parser_subcommands.add_parser(f"{self.name}-status", help=f"Get current value for {self.name}")
        status_parser.set_defaults(func=lambda l, *args, **kwargs: self.command_status_cli(**kwargs))

        if writeable:
            enable_parser = parser_subcommands.add_parser(f"{self.name}-enable", help=f"Enable {self.name}")
            enable_parser.set_defaults(func=lambda l, *args, **kwargs: self.command_enable_cli(**kwargs))

            disable_parser = parser_subcommands.add_parser(f"{self.name}-disable", help=f"Disable {self.name}")
            disable_parser.set_defaults(func=lambda l, *args, **kwargs: self.command_disable_cli(**kwargs))

        if cmd_group is not None:
            cmd_group.append(self)

    def set_model(self, model: LegionModelFacade):
        self.model = model

    def check_if_exist(self):
        if self.exists():
            return True
        print("Command not available because feature is not available or kernel module is not loaded.")
        return False

    def command_status_cli(self, **_) -> int:
        if self.check_if_exist():
            return self.command_status()
        return EXIT_FEATURE_UNAVAILABLE

    def command_enable_cli(self, **_) -> int:
        if self.check_if_exist():
            return self.command_enable()
        return EXIT_FEATURE_UNAVAILABLE

    def command_disable_cli(self, **_) -> int:
        if self.check_if_exist():
            return self.command_disable()
        return EXIT_FEATURE_UNAVAILABLE

    def exists(self) -> bool:
        return False

    def command_status(self, **_) -> int:
        return EXIT_OK

    def command_enable(self, **_) -> int:
        return EXIT_NOT_IMPLEMENTED

    def command_disable(self, **_) -> int:
        return EXIT_NOT_IMPLEMENTED


class MiniFancurveFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("minifancurve", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.fancurve_io.has_minifancurve()

    def command_status(self, **_) -> int:
        print(self.model.fancurve_io.get_minifancuve())
        return 0

    def command_enable(self, **_) -> int:
        self.model.fancurve_io.set_minifancuve(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.fancurve_io.set_minifancuve(False)
        return 0


class LockFanControllerFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("lockfancontroller", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.lockfancontroller.exists()

    def command_status(self, **_) -> int:
        print(self.model.lockfancontroller.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.lockfancontroller.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.lockfancontroller.set(False)
        return 0


class FanUnlockFeatureCommand(CLIFeatureCommand):
    """Lift the firmware-imposed fan ceiling. See FanUnlock in legion.py."""

    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("fan-unlock", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.fan_unlock.exists()

    def command_status(self, **_) -> int:
        print(self.model.fan_unlock.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.fan_unlock.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.fan_unlock.set(False)
        return 0


class MaximumFanSpeedFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("maximumfanspeed", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.maximum_fanspeed.exists()

    def command_status(self, **_) -> int:
        print(self.model.maximum_fanspeed.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.maximum_fanspeed.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.maximum_fanspeed.set(False)
        return 0


class BatteryConservationFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("batteryconservation", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.battery_conservation.exists()

    def command_status(self, **_) -> int:
        print(self.model.battery_conservation.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.battery_conservation.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.battery_conservation.set(False)
        return 0


class FnLockFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("fnlock", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.fn_lock.exists()

    def command_status(self, **_) -> int:
        print(self.model.fn_lock.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.fn_lock.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.fn_lock.set(False)
        return 0


class TouchpadFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("touchpad", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.touchpad.exists()

    def command_status(self, **_) -> int:
        print(self.model.touchpad.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.touchpad.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.touchpad.set(False)
        return 0


class CameraPowerFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("camera-power", parser_subcommands, cmd_group, False)
        self.model = model

    def exists(self) -> bool:
        return self.model.camera_power.exists()

    def command_status(self, **_) -> int:
        print(self.model.camera_power.get())
        return 0


class OnPowerSupplyFeatureCommand(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("on-power-supply", parser_subcommands, cmd_group, False)
        self.model = model

    def exists(self) -> bool:
        return self.model.on_power_supply.exists()

    def command_status(self, **_) -> int:
        print(self.model.on_power_supply.get())
        return 0


class AlwaysOnUsbCharging(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("always-on-usb-charging", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.always_on_usb_charging.exists()

    def command_status(self, **_) -> int:
        print(self.model.always_on_usb_charging.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.always_on_usb_charging.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.always_on_usb_charging.set(False)
        return 0


class InstantBootAC(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("instant-boot-ac", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.instant_boot_ac.exists()

    def command_status(self, **_) -> int:
        print(self.model.instant_boot_ac.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.instant_boot_ac.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.instant_boot_ac.set(False)
        return 0


class InstantBootUSBPD(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("instant-boot-usb-pd", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.instant_boot_usb_pd.exists()

    def command_status(self, **_) -> int:
        print(self.model.instant_boot_usb_pd.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.instant_boot_usb_pd.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.instant_boot_usb_pd.set(False)
        return 0


class RapidCharging(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("rapid-charging", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.rapid_charging.exists()

    def command_status(self, **_) -> int:
        print(self.model.rapid_charging.get())
        return 0

    def command_enable(self, **_) -> int:
        self.model.rapid_charging.set(True)
        return 0

    def command_disable(self, **_) -> int:
        self.model.rapid_charging.set(False)
        return 0


class HybridMode(CLIFeatureCommand):
    def __init__(self, parser_subcommands, model: LegionModelFacade, cmd_group: list):
        super().__init__("hybrid-mode", parser_subcommands, cmd_group)
        self.model = model

    def exists(self) -> bool:
        return self.model.gsync.exists()

    def command_status(self, **_) -> int:
        print("This is the current state. Changing it by setting it will apply only after a reboot.")
        print(self.model.gsync.get())
        return 0

    def command_enable(self, **_) -> int:
        print("Changes will only apply after a reboot.")
        self.model.gsync.set(True)
        return 0

    def command_disable(self, **_) -> int:
        print("Changes will only apply after a reboot.")
        self.model.gsync.set(False)
        return 0


def autocomplete_install(_, **__) -> int:
    cmd = f'eval "$(register-python-argcomplete {__file__})"'
    print("PLEASE RUN THE COMMAND:")
    print(cmd)


def fancurve_write_preset_to_hw(legion: LegionModelFacade, presetname: str, **_) -> int:
    # pylint: disable=unused-argument
    legion.fancurve_write_preset_to_hw(presetname, write_minifancurve=True)
    print(f"Successfully wrote preset {presetname} to hardware")
    return 0


def fancurve_write_hw_to_preset(legion: LegionModelFacade, presetname: str, **_) -> int:
    # pylint: disable=unused-argument
    legion.fancurve_write_hw_to_preset(presetname)
    print(f"Successfully wrote hardware to preset {presetname}")
    return 0


def fancurve_write_file_to_hw(legion: LegionModelFacade, filename: str, **_) -> int:
    # pylint: disable=unused-argument
    legion.fancurve_write_file_to_hw(filename, write_minifancurve=True)
    print(f"Successfully wrote fan curve from file {filename} to hardware")
    return 0


def fancurve_write_hw_to_file(legion: LegionModelFacade, filename: str, **_) -> int:
    # pylint: disable=unused-argument
    legion.fancurve_write_hw_to_file(filename)
    print(f"Successfully wrote fan curve from hardware to file {filename}")
    return 0


def fancurve_write_preset_for_current_profile(legion: LegionModelFacade, **_) -> int:
    # pylint: disable=unused-argument
    written = legion.fancurve_write_preset_for_current_profile(write_minifancurve=True)
    if not written:
        print(
            "No fan curve preset exists for the current power mode, so nothing was"
            " written to the hardware. Presets ship for the balanced and"
            " performance modes; use fancurve-write-file-to-hw with an explicit"
            " file for any other mode.",
            file=sys.stderr,
        )
        return 1
    return 0


def conservation_apply_mode_for_current_battery_capacity(
    legion: LegionModelFacade, lowerlimit=50, upperlimit=60, **_
) -> int:
    print(legion.conservation_apply_mode_for_current_battery_capacity(lowerlimit, upperlimit))
    return 0


def monitor(legion: LegionModelFacade, period=None, **_) -> int:
    print("Starting monitoring:")
    legion.run_monitors(period_s=period)
    return 0


def set_feature(legion: LegionModelFacade, name, values, **_) -> int:
    log.setLevel("INFO")
    if legion.set_feature_to_str_value(name, values):
        return EXIT_OK
    print("Feature not found.")
    for feat in legion.get_all_features():
        print(feat)
    return EXIT_FEATURE_NOT_FOUND


def _switch_integrated_live(graphics):
    # The control helper sends SIGTERM when its session ends.
    def cancel_switch(_signum, _frame):
        raise InterruptedError("The live graphics switch was canceled.")

    previous = signal.signal(signal.SIGTERM, cancel_switch)
    try:
        return graphics.switch_integrated_live()
    finally:
        signal.signal(signal.SIGTERM, previous)


def _run_graphics_action(graphics, args):
    action = args.graphics_action
    if action == "choices":
        return "\n".join(mode.value for mode in graphics.choices())
    if action == "status":
        return json.dumps(graphics.status())
    if action == "switch-integrated-live":
        return _switch_integrated_live(graphics)
    if action == "boot-default":
        return graphics.set_boot_default(BootDefault(args.policy))
    if action == "set":
        message = graphics.set(Mode(args.mode))
        return json.dumps(graphics.status()) if args.json else message
    return graphics.apply()


def graphics_mode(args):
    graphics = GraphicsMode()
    try:
        if args.graphics_action == "boot-support":
            graphics.configure_boot_support(BootSupportAction(args.boot_action))
        elif not graphics.choices():
            if args.graphics_action == "apply":
                return EXIT_OK
            print("The firmware does not expose graphics modes.", file=sys.stderr)
            return EXIT_FEATURE_UNAVAILABLE
        else:
            print(_run_graphics_action(graphics, args))
    except LiveSwitchIncomplete as error:
        print(f"Live graphics switch incomplete. {error}", file=sys.stderr)
        return 3
    except LiveSwitchBlocked as error:
        print(f"Live switch blocked: {error}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Graphics mode: {error}", file=sys.stderr)
        return 1
    return EXIT_OK


def add_graphics_commands(subcommands):
    parser = subcommands.add_parser("graphics-mode", help="Read, select, or apply a firmware graphics mode")
    actions = parser.add_subparsers(dest="graphics_action", required=True)
    actions.add_parser("choices", help="List the graphics modes advertised by firmware")
    status = actions.add_parser("status", help="Show the selected mode and NVIDIA state as JSON")
    status.add_argument("--json", action="store_true", help="Show JSON output")
    mode = actions.add_parser("set", help="Select a graphics mode")
    mode.add_argument("mode", choices=[Mode.HYBRID.value, Mode.IGPU_ONLY.value, Mode.DISCRETE.value])
    mode.add_argument("--json", action="store_true", help="Show JSON output")
    actions.add_parser("switch-integrated-live", help="Ask the desktop to release NVIDIA and try iGPU-only now")
    actions.add_parser("apply", help="Apply iGPU-only at startup before sign-in")
    boot = actions.add_parser("boot-support", help="Manage iGPU-only startup setup")
    boot.add_argument("boot_action", choices=[action.value for action in BootSupportAction])
    boot_default = actions.add_parser("boot-default", help="Configure whether every boot starts in iGPU-only")
    boot_default.add_argument("policy", choices=[policy.value for policy in BootDefault])


def create_argparser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Legion CLI")
    parser.add_argument(
        "--donotexpecthwmon", action="store_true", help="Do not check hwmon dir when not needed", default=False
    )
    parser.add_argument("--loglevel", type=str, help="Level of log output", choices=loglevels, default="ERROR")

    subcommands = parser.add_subparsers(title="subcommands", dest="subcommand")

    autocomplete_install_parser = subcommands.add_parser(
        "autocomplete-install", help="Install autocompletion in shell for this tool"
    )
    autocomplete_install_parser.set_defaults(func=autocomplete_install)

    preset_to_hw_parser = subcommands.add_parser(
        "fancurve-write-preset-to-hw", help="Write fan curve from preset to hardware"
    )
    preset_to_hw_parser.add_argument("presetname", type=str, help="Name of the preset")
    preset_to_hw_parser.add_argument("--preset-dir", type=str, help="Path of the directory with presets")
    preset_to_hw_parser.set_defaults(func=fancurve_write_preset_to_hw)

    hw_to_preset_parser = subcommands.add_parser(
        "fancurve-write-hw-to-preset", help="Write fan curve from hardware to preset"
    )
    hw_to_preset_parser.add_argument("presetname", type=str, help="Name of the preset")
    hw_to_preset_parser.add_argument("--preset-dir", type=str, help="Path of the directory with presets")
    hw_to_preset_parser.set_defaults(func=fancurve_write_hw_to_preset)

    file_to_hw_parser = subcommands.add_parser(
        "fancurve-write-file-to-hw", help="Write fan curve from file to hardware"
    )
    file_to_hw_parser.add_argument("filename", type=str, help="Name of the file")
    file_to_hw_parser.set_defaults(func=fancurve_write_file_to_hw)

    hw_to_file_parser = subcommands.add_parser(
        "fancurve-write-hw-to-file", help="Write fan curve from hardware to file"
    )
    hw_to_file_parser.add_argument("filename", type=str, help="Name of the file")
    hw_to_file_parser.set_defaults(func=fancurve_write_hw_to_file)

    hw_to_file_parser = subcommands.add_parser(
        "fancurve-write-current-preset-to-hw",
        help="Write fan curve for the current profile (power mode, power supply status) to hardware",
    )
    hw_to_file_parser.set_defaults(func=fancurve_write_preset_for_current_profile)

    custom_conservation_mode = subcommands.add_parser(
        "custom-conservation-mode-apply", help="Turn conservation mode on or off depending on battery level"
    )
    custom_conservation_mode.add_argument(
        "lowerlimit", type=int, help="Limit when conservation mode should be turned off, e.g. 60", default=61
    )
    custom_conservation_mode.add_argument(
        "upperlimit", type=int, help="Limit when conservation mode should be turned on, e.g. 80", default=81
    )
    custom_conservation_mode.set_defaults(func=conservation_apply_mode_for_current_battery_capacity)

    monitor_cmd = subcommands.add_parser("monitor", help="Run monitors with notifications")
    monitor_cmd.add_argument("period", type=int, nargs="?", help="Monitoring period in seconds", default=60)
    monitor_cmd.set_defaults(func=monitor)

    set_feature_cmd = subcommands.add_parser("set-feature", help="Set feature")
    set_feature_cmd.add_argument("name", type=str, help="Name of feature")
    set_feature_cmd.add_argument("values", type=str, help="Value of feature", nargs="+")
    set_feature_cmd.set_defaults(func=set_feature)

    add_graphics_commands(subcommands)

    bootlogo_parser = subcommands.add_parser("boot-logo", help="Custom Boot Logo")
    bootlogo_sub = bootlogo_parser.add_subparsers(dest="bootlogo_cmd")
    enable_parser = bootlogo_sub.add_parser("enable", help="Set Boot Logo")
    enable_parser.add_argument("image_path", type=str, help="Path to the image to be used")
    enable_parser.set_defaults(func=boot_logo_enable)
    restore_parser = bootlogo_sub.add_parser("restore", help="Restore modified boot logo")
    restore_parser.set_defaults(func=boot_logo_restore)
    status_parser = bootlogo_sub.add_parser("status", help="View status")
    status_parser.set_defaults(func=boot_logo_status)

    return parser, subcommands


def boot_logo_enable(legion: LegionModelFacade, image_path: str, **kwargs) -> int:  # pylint: disable=unused-argument
    try:
        legion.enable_boot_logo(image_path)
        print("Boot Logo enabled.")
        return 0
    except Exception as e:  # pylint: disable=broad-exception-caught
        print(f"Error enabling Boot Logo: {e}")
        return 1


def boot_logo_restore(legion: LegionModelFacade, **kwargs) -> int:  # pylint: disable=unused-argument
    try:
        legion.restore_boot_logo()
        print("Boot Logo restored.")
        return 0
    except Exception as e:  # pylint: disable=broad-exception-caught
        print(f"Error restoring boot logo: {e}")
        return 1


def boot_logo_status(legion: LegionModelFacade, **kwargs) -> int:  # pylint: disable=unused-argument
    is_on, w, h = legion.get_boot_logo_status()
    print(f"Current Boot Logo status: {'ON' if is_on else 'OFF'}; Required image dimensions: {w} x {h}")
    return 0


def main():
    parser, subcommands = create_argparser()

    cmd_group = []
    MiniFancurveFeatureCommand(subcommands, None, cmd_group)
    LockFanControllerFeatureCommand(subcommands, None, cmd_group)
    FanUnlockFeatureCommand(subcommands, None, cmd_group)
    MaximumFanSpeedFeatureCommand(subcommands, None, cmd_group)
    BatteryConservationFeatureCommand(subcommands, None, cmd_group)
    FnLockFeatureCommand(subcommands, None, cmd_group)
    TouchpadFeatureCommand(subcommands, None, cmd_group)
    CameraPowerFeatureCommand(subcommands, None, cmd_group)
    OnPowerSupplyFeatureCommand(subcommands, None, cmd_group)
    AlwaysOnUsbCharging(subcommands, None, cmd_group)
    InstantBootAC(subcommands, None, cmd_group)
    InstantBootUSBPD(subcommands, None, cmd_group)
    RapidCharging(subcommands, None, cmd_group)
    HybridMode(subcommands, None, cmd_group)

    # only add autocompletion if package is installed
    if argcomplete is not None:
        argcomplete.autocomplete(parser)

    args = parser.parse_args()
    log.setLevel(args.loglevel)

    if args.subcommand is None:
        parser.print_help()
        return 0
    if args.subcommand == "graphics-mode":
        return graphics_mode(args)
    legion = LegionModelFacade(expect_hwmon=not args.donotexpecthwmon)
    for cmd in cmd_group:
        cmd.set_model(legion)
    # set global options
    if "preset_dir" in args and args.preset_dir is not None:
        legion.set_preset_folder(args.preset_dir)

    return args.func(legion, **vars(args))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FileNotFoundError as err:
        log.error(str(err))
        print(
            "Error: The kernel module is not loaded or the hwmon directory was not found. "
            "Are you sure 'legion-laptop' is loaded? Use '--donotexpecthwmon' to proceed without hwmon access.",
            file=sys.stderr,
        )
        sys.exit(1)
    except RuntimeError as err:
        log.error(str(err))
        sys.exit(1)
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as err:
        log.error(str(err))
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)
