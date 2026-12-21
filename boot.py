import board
import digitalio
import storage


USB_DISABLE_PIN = board.GP18


def read_switch_active_low(pin):
	switch = digitalio.DigitalInOut(pin)
	switch.switch_to_input(pull=digitalio.Pull.UP)
	value = not switch.value
	switch.deinit()
	return value


usb_disabled = read_switch_active_low(USB_DISABLE_PIN)
print("USB storage disable switch:", "ON" if usb_disabled else "OFF")

# Disable the CIRCUITPY USB drive only when the switch is active.
if usb_disabled:
	storage.disable_usb_drive()
	# USB storage is off, so keep the filesystem writable for the app.
	storage.remount("/", False)
else:
	# USB storage is on; make the filesystem read-only for CircuitPython
	# so the host can write to the drive.
	storage.remount("/", True)
