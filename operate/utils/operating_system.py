import pyautogui
import platform
import time
import math
# import pygetwindow as gw

from operate.utils.misc import convert_percent_to_decimal


class OperatingSystem:
    def write(self, content):
        try:
            content = content.replace("\n", "\n")
            for char in content:
                pyautogui.write(char)
        except Exception as e:
            print("[OperatingSystem][write] error:", e)

    def press(self, keys):
        try:
            for key in keys:
                pyautogui.keyDown(key)
            time.sleep(0.1)
            for key in keys:
                pyautogui.keyUp(key)
        except Exception as e:
            print("[OperatingSystem][press] error:", e)

    def mouse(self, click_detail, click=True):
        try:
            x = convert_percent_to_decimal(click_detail.get("x"))
            y = convert_percent_to_decimal(click_detail.get("y"))

            if click_detail and isinstance(x, float) and isinstance(y, float):
                self.click_at_percentage(x, y, click=click)

        except Exception as e:
            print("[OperatingSystem][mouse] error:", e)

    def scroll(self, direction):
        try:
            if direction == "up":
                pyautogui.scroll(1000)
            elif direction == "down":
                pyautogui.scroll(-1000)
        except Exception as e:
            print("[OperatingSystem][scroll] error:", e)

    def click_at_percentage(
        self,
        x_percentage,
        y_percentage,
        duration=0.2,
        circle_radius=50,
        circle_duration=0.5,
        click=True,
    ):
        try:
            # Bring the window to the front
            # try:
            #     window = gw.getActiveWindow()
            #     if window:
            #         window.activate()
            # except Exception as e:
            #     print(f"[OperatingSystem][click_at_percentage] Failed to focus window: {e}")

            screen_width, screen_height = pyautogui.size()
            x_pixel = int(screen_width * float(x_percentage))
            y_pixel = int(screen_height * float(y_percentage))

            pyautogui.moveTo(x_pixel, y_pixel, duration=duration)

            if click:
                pyautogui.click(x_pixel, y_pixel)
        except Exception as e:
            print("[OperatingSystem][click_at_percentage] error:", e)
