#!/bin/bash
# Turbo fan ON - set both fans to maximum speed
if [ ! -f /proc/acpi/call ]; then
    sudo modprobe acpi_call 2>/dev/null
fi

DMI_ROOT="${DMI_ROOT:-/sys/class/dmi/id}"

# Convert a fan percentage to the WMAE 0x12 value, matching fan_value() in
# smartfan.sh. On 83DG (Legion 5 16IRX9) the EC reads the low byte as target
# RPM / 100 (max 56 = 5600 RPM, fan1_max), so 100% is 56 = 0x38. Other
# models, including 83KY, keep the original pct * 100 encoding
# (100% = 10000 = 0x10 0x27) until their EC is probed.
fan_value() {
    local pct=$1
    case "$(cat "$DMI_ROOT/product_name" 2>/dev/null)" in
        83DG) echo $((pct * 56 / 100)) ;;
        *) echo $((pct * 100)) ;;
    esac
}

val=$(fan_value 100)
b0=$(printf '0x%02x' $((val & 0xFF)))
b1=$(printf '0x%02x' $(((val >> 8) & 0xFF)))

echo "\_SB_.GZFD.WMAE 0 0x12 {0x01, 0x00, 0x03, 0x04, $b0, $b1, 0x00, 0x00}" | sudo tee /proc/acpi/call > /dev/null
cat /proc/acpi/call > /dev/null
echo "\_SB_.GZFD.WMAE 0 0x12 {0x02, 0x00, 0x03, 0x04, $b0, $b1, 0x00, 0x00}" | sudo tee /proc/acpi/call > /dev/null
cat /proc/acpi/call > /dev/null
echo "Turbo fans ON - full speed"
