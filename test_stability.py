import usb.core
import usb.util
import libusb_package
import time

dev = usb.core.find(
    idVendor=0x16C0,
    idProduct=0x05DC,
    backend=libusb_package.get_libusb1_backend()
)

if dev is None:
    raise RuntimeError("Fant ikke uDMX")

print("uDMX tilkoblet")

success = 0
errors = 0

try:
    for i in range(300):
        try:
            dev.ctrl_transfer(
                0x40,
                1,
                i % 256,
                0,
                bytes(1),
                timeout=1000
            )

            success += 1

        except usb.core.USBError as e:
            errors += 1
            print(f"USB-feil: {e}")

        print(f"Vellykket: {success} | Feil: {errors}")
        time.sleep(0.2)

except KeyboardInterrupt:
    pass

finally:
    usb.util.dispose_resources(dev)

    print(f"\nVellykket: {success}")
    print(f"Feil: {errors}")