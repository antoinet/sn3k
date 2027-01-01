# Runs when the ESP32 starts: join the Wi-Fi, then play.
import time

import machine
import network

import secrets
from app import run  # before the Wi-Fi takes its share of the memory

machine.freq(240000000)
network.hostname("sn3k")  # makes http://sn3k.local work
wifi = network.WLAN(network.STA_IF)
wifi.active(True)
wifi.config(pm=wifi.PM_NONE)  # answers faster
wifi.connect(secrets.WIFI_NAME, secrets.WIFI_PASSWORD)
print("Joining the Wi-Fi", end="")
for _ in range(60):
    if wifi.isconnected():
        break
    print(".", end="")
    time.sleep(0.5)
else:
    print("\nNo Wi-Fi. Starting again in 10 seconds. Check secrets.py if this goes on.")
    time.sleep(10)
    machine.reset()
print("\nSetup page: http://%s/setup" % wifi.ifconfig()[0])
try:
    run.start(secrets.RELAY, secrets.DEVICE_TOKEN)
except KeyboardInterrupt:
    print("Stopped. Ctrl+D starts again.")
except Exception as error:  # for example no memory: a fresh start is better than a dark curtain
    import sys
    sys.print_exception(error)
    time.sleep(5)
    machine.reset()
