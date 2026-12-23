"""Use a Switch (or other) game controller as a mouse on Windows.

Setup:  pip install pygame-ce
Run:    python controller_mouse.py
Test:   python controller_mouse.py --test   (prints what each button sends)
"""
import ctypes
import os
import sys
import time

# These must be set before pygame is imported.
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # work while other apps have focus
os.environ["SDL_JOYSTICK_HIDAPI_SWITCH"] = "1"
os.environ["SDL_GAMECONTROLLER_USE_BUTTON_LABELS"] = "1"  # "A" means the button labelled A
os.environ["SDL_VIDEODRIVER"] = "dummy"                   # no window needed
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import pygame
from pygame._sdl2 import controller

POINTER_SPEED = 1400   # pixels per second at full stick
PRECISION = 0.3        # speed multiplier while L (or the left stick click) is held
SCROLL_SPEED = 1500    # wheel units per second (120 = one notch)
DEADZONE = 0.15        # raise this if the pointer drifts
SWITCH_REPEAT = 0.25   # seconds between steps while the stick is held in the switcher

user32 = ctypes.windll.user32 if sys.platform == "win32" else None


def mouse(flags, dx=0, dy=0, data=0):
    user32.mouse_event(flags, dx, dy, data, 0)


def move(dx, dy):
    """Move as real mouse input, so that apps register drags.

    Uses absolute coordinates to avoid Windows pointer acceleration.
    """
    point = (ctypes.c_long * 2)()
    user32.GetCursorPos(point)
    left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # all monitors
    x = max(0, min(width - 1, point[0] + dx - left))
    y = max(0, min(height - 1, point[1] + dy - top))
    # MOVE | ABSOLUTE | VIRTUALDESK, scaled to 0..65535 and rounded up
    mouse(0x0001 | 0x8000 | 0x4000, -(-x * 65536 // width), -(-y * 65536 // height))


def key(vk, down):
    extended = 1 if vk in (0x25, 0x26, 0x27, 0x28, 0x5B) else 0
    user32.keybd_event(vk, 0, extended | (0 if down else 2), 0)


def toggle_keyboard():
    """Win+Ctrl+O opens or closes the Windows on-screen keyboard."""
    for vk in (0x5B, 0x11, 0x4F):
        key(vk, True)
    for vk in (0x4F, 0x11, 0x5B):
        key(vk, False)


def stick(value):
    """Turn a raw axis into -1..1 with a deadzone and a gentle curve."""
    v = max(-1.0, min(1.0, value / 32767))
    if abs(v) < DEADZONE:
        return 0.0
    scaled = (abs(v) - DEADZONE) / (1 - DEADZONE)
    return scaled ** 2 * (1 if v > 0 else -1)


def find_controller():
    for i in range(pygame.joystick.get_count()):
        name = pygame.joystick.Joystick(i).get_name()
        print(f"Found: {name}")
        if controller.is_controller(i):
            return controller.Controller(i)
        print("  ...but it has no standard button layout, so this script can't use it.")
    return None


def button_test(pad):
    """Print what is pressed, both as SDL maps it and as the hardware reports it."""
    names = {getattr(pygame, n): n.replace("CONTROLLER_BUTTON_", "")
             for n in dir(pygame) if n.startswith("CONTROLLER_BUTTON_") and not n.endswith(("MAX", "INVALID"))}
    raw = pad.as_joystick()
    print(f"Controller: {raw.get_name()}")
    print("Press one button at a time, leaving the sticks alone. Ctrl+C to stop.")
    rest = [raw.get_axis(i) for i in range(raw.get_numaxes())]
    last = None
    while pad.attached():
        time.sleep(1 / 60)
        pygame.event.pump()
        mapped = [name for number, name in sorted(names.items()) if pad.get_button(number)]
        for label, axis in (("ZL trigger", pygame.CONTROLLER_AXIS_TRIGGERLEFT),
                            ("ZR trigger", pygame.CONTROLLER_AXIS_TRIGGERRIGHT)):
            if pad.get_axis(axis) > 16000:
                mapped.append(label)
        buttons = [i for i in range(raw.get_numbuttons()) if raw.get_button(i)]
        hats = [raw.get_hat(i) for i in range(raw.get_numhats()) if raw.get_hat(i) != (0, 0)]
        axes = [i for i in range(len(rest)) if abs(raw.get_axis(i) - rest[i]) > 0.5]
        state = mapped, buttons, hats, axes
        if state != last:
            last = state
            if any(state):
                print(f"mapped: {mapped}   raw buttons: {buttons}   hats: {hats}   axes: {axes}")


def main():
    if user32 is None:
        sys.exit("This script only works on Windows.")
    user32.SetProcessDPIAware()
    pygame.display.init()
    pygame.joystick.init()
    controller.init()

    time.sleep(1)
    pygame.event.pump()
    pad = find_controller()
    if pad is None:
        sys.exit("No usable controller. Check the cable (it must carry data) and close Steam.")
    if "--test" in sys.argv:
        try:
            button_test(pad)
        except KeyboardInterrupt:
            pass
        return

    print("Left stick: move      Right stick: scroll     L (hold): slow/precise")
    print("Hold R: window switcher, pick with left stick or D-pad, release to open")
    print("A or ZR: left click   B or ZL: right click    D-pad: arrow keys")
    print("X: on-screen keyboard  Y: Escape   +: pause   -: quit")

    # button -> (mouse down flag, mouse up flag)
    clicks = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}
    arrows = {
        pygame.CONTROLLER_BUTTON_DPAD_LEFT: 0x25,
        pygame.CONTROLLER_BUTTON_DPAD_UP: 0x26,
        pygame.CONTROLLER_BUTTON_DPAD_RIGHT: 0x27,
        pygame.CONTROLLER_BUTTON_DPAD_DOWN: 0x28,
    }
    held, was = {}, {}
    paused = False
    switching = False  # True while Alt is held down for window switching
    next_step = 0.0
    rem_x = rem_y = rem_sx = rem_sy = 0.0
    last = time.perf_counter()

    def pressed(button):
        """True only on the frame the button goes down."""
        now = pad.get_button(button)
        fresh = now and not was.get(button)
        was[button] = now
        return fresh

    def hold(name, want, down, up):
        if want != held.get(name, False):
            (down if want else up)()
            held[name] = want

    def tap(vk):
        key(vk, True)
        key(vk, False)

    def end_switch():
        """Let go of Alt, which opens the highlighted window."""
        nonlocal switching
        if switching:
            key(0x12, False)
            switching = False

    def release_all():
        end_switch()
        for name, (down, up) in clicks.items():
            hold(name, False, lambda: None, lambda: mouse(up))
        for vk in arrows.values():
            hold(vk, False, lambda: None, lambda: key(vk, False))

    try:
        while pad.attached():
            time.sleep(1 / 120)
            pygame.event.pump()
            now = time.perf_counter()
            dt, last = min(now - last, 0.05), now

            if pressed(pygame.CONTROLLER_BUTTON_BACK):
                break
            if pressed(pygame.CONTROLLER_BUTTON_START):
                paused = not paused
                release_all()
                print("Paused" if paused else "Resumed")
            kb = pressed(pygame.CONTROLLER_BUTTON_X)
            esc = pressed(pygame.CONTROLLER_BUTTON_Y)
            if paused:
                continue
            if kb:
                toggle_keyboard()
            if esc:
                key(0x1B, True)
                key(0x1B, False)

            if pad.get_button(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER):
                if not switching:
                    for name, (down, up) in clicks.items():
                        hold(name, False, lambda: None, lambda: mouse(up))
                    key(0x12, True)   # Alt stays down until R is released
                    tap(0x09)         # Tab opens the switcher
                    switching = True
                    next_step = now
                x = stick(pad.get_axis(pygame.CONTROLLER_AXIS_LEFTX))
                y = stick(pad.get_axis(pygame.CONTROLLER_AXIS_LEFTY))
                if max(abs(x), abs(y)) < 0.25:   # stick centred: next push steps at once
                    next_step = now
                elif now >= next_step:
                    if abs(x) >= abs(y):
                        tap(0x27 if x > 0 else 0x25)
                    else:
                        tap(0x28 if y > 0 else 0x26)
                    next_step = now + SWITCH_REPEAT
                for button, vk in arrows.items():
                    hold(vk, bool(pad.get_button(button)), lambda: key(vk, True), lambda: key(vk, False))
                continue
            end_switch()

            slow = PRECISION if (pad.get_button(pygame.CONTROLLER_BUTTON_LEFTSHOULDER)
                                 or pad.get_button(pygame.CONTROLLER_BUTTON_LEFTSTICK)) else 1.0
            rem_x += stick(pad.get_axis(pygame.CONTROLLER_AXIS_LEFTX)) * POINTER_SPEED * slow * dt
            rem_y += stick(pad.get_axis(pygame.CONTROLLER_AXIS_LEFTY)) * POINTER_SPEED * slow * dt
            dx, dy = int(rem_x), int(rem_y)
            rem_x, rem_y = rem_x - dx, rem_y - dy
            if dx or dy:
                move(dx, dy)

            rem_sy -= stick(pad.get_axis(pygame.CONTROLLER_AXIS_RIGHTY)) * SCROLL_SPEED * dt
            rem_sx += stick(pad.get_axis(pygame.CONTROLLER_AXIS_RIGHTX)) * SCROLL_SPEED * dt
            sy, sx = int(rem_sy), int(rem_sx)
            rem_sy, rem_sx = rem_sy - sy, rem_sx - sx
            if sy:
                mouse(0x0800, data=sy)
            if sx:
                mouse(0x1000, data=sx)

            wants = {
                "left": pad.get_button(pygame.CONTROLLER_BUTTON_A)
                or pad.get_axis(pygame.CONTROLLER_AXIS_TRIGGERRIGHT) > 16000,
                "right": pad.get_button(pygame.CONTROLLER_BUTTON_B)
                or pad.get_axis(pygame.CONTROLLER_AXIS_TRIGGERLEFT) > 16000,
            }
            for name, (down, up) in clicks.items():
                hold(name, bool(wants[name]), lambda: mouse(down), lambda: mouse(up))
            for button, vk in arrows.items():
                hold(vk, bool(pad.get_button(button)), lambda: key(vk, True), lambda: key(vk, False))
    except KeyboardInterrupt:
        pass
    finally:
        release_all()
        print("Stopped.")


if __name__ == "__main__":
    main()
