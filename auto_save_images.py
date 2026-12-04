# -*- coding: utf-8 -*-
"""
批量“另存图片”自动按键助手

对当前正在浏览的图片窗口，重复执行下面这一套动作（每步间隔 1 秒，可调）：
    Ctrl+S  ->  输入文件名(0001)  ->  回车  ->  方向键 →（下一张）

两种停止方式：
    A. 指定张数：处理完 N 张就停。
    B. 存到最后一张：张数直接回车即进入此模式。程序通过哈希值判断是否已到末尾——
       连续 3 张（按像素内容算 MD5）完全相同，说明看图软件已经翻不动了，
       于是把后面多存的两张删掉，只留一张，然后停止。

紧急停止：按 F12，或把鼠标甩到屏幕左上角。

用法示例：
    自动另存图片.exe                                   # 双击运行，按提示回答几个问题
    自动另存图片.exe --count 30 --start 1 --dir D:\\out  # 存 30 张，编号从 0001 起，顺带做末尾检测
    自动另存图片.exe --dir D:\\out                     # 不指定张数 = 一直存到最后一张
    自动另存图片.exe --dry-run --count 2              # 演练模式：只打印动作，不真的按键
"""

import argparse
import ctypes
import hashlib
import os
import sys
import time
from pathlib import Path

import pyautogui
import pyperclip

try:
    from PIL import Image
except ImportError:  # 没装 Pillow 时退化为按文件字节算哈希
    Image = None

pyautogui.FAILSAFE = True   # 鼠标移到屏幕左上角 → 抛异常并停止
pyautogui.PAUSE = 0.05

VK_F12 = 0x7B
_kernel32 = ctypes.windll.kernel32
_user32 = ctypes.windll.user32
DRY_RUN = False

IMAGE_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp",
              ".gif", ".webp", ".tif", ".tiff", ".heic", ".heif"}


class StopRequest(Exception):
    pass


def init_console() -> None:
    """把控制台代码页切到 UTF-8，避免中文显示成乱码"""
    try:
        _kernel32.SetConsoleOutputCP(65001)
        _kernel32.SetConsoleCP(65001)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def stop_pressed() -> bool:
    """全局检测 F12 是否被按下（不依赖窗口焦点）"""
    return bool(_user32.GetAsyncKeyState(VK_F12) & 0x8000)


def wait(seconds: float) -> None:
    """等待若干秒，期间以 50ms 为周期轮询停止键，避免漏掉短按"""
    end = time.time() + seconds
    while True:
        if stop_pressed():
            raise StopRequest()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.05, left))


def hotkey(*keys) -> None:
    if DRY_RUN:
        print("     [演练] {}".format(" + ".join(keys)))
    else:
        pyautogui.hotkey(*keys)


def tap(key) -> None:
    if DRY_RUN:
        print("     [演练] {}".format(key))
    else:
        pyautogui.press(key)


# ---------------------------------------------------------------- 文件比对部分

def image_fingerprint(path: Path):
    """给图片算一个内容指纹：优先按解码后的像素算，尽量不受 EXIF/时间戳影响"""
    if Image is not None:
        try:
            with Image.open(path) as im:
                rgb = im.convert("RGB")
                return hashlib.md5(rgb.tobytes()).hexdigest()
        except Exception:
            pass
    try:
        h = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def list_images(folder: Path):
    try:
        with os.scandir(folder) as it:
            return [Path(e.path) for e in it
                    if e.is_file() and os.path.splitext(e.name)[1].lower() in IMAGE_EXTS]
    except OSError:
        return []


def scan_new_image(folder: Path, seen: set, timeout: float = 2.0):
    """等最多 timeout 秒，返回文件夹里新出现的那张图（按修改时间取最新的）"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        cands = []
        for p in list_images(folder):
            if str(p) in seen:
                continue
            try:
                cands.append((p.stat().st_mtime, p))
            except OSError:
                pass
        if cands:
            cands.sort(key=lambda x: x[0])
            newest = cands[-1][1]
            try:
                size1 = newest.stat().st_size
                time.sleep(0.15)
                size2 = newest.stat().st_size
            except OSError:
                size1 = size2 = -1
            if size1 == size2 and size1 > 0:
                return newest
        time.sleep(0.2)
    return None


# ---------------------------------------------------------------- 按键动作部分

def do_save(filename: str, interval: float, mode: str) -> None:
    """Ctrl+S → 全选旧名字 → 输入新名字 → 回车"""
    hotkey("ctrl", "s")
    wait(interval)

    hotkey("ctrl", "a")
    if mode == "paste":
        if DRY_RUN:
            print("     [演练] 粘贴 {}".format(filename))
        else:
            pyperclip.copy(filename)
            pyautogui.hotkey("ctrl", "v")
    elif DRY_RUN:
        print("     [演练] 键入 {}".format(filename))
    else:
        pyautogui.write(filename, interval=0.02)
    wait(interval)

    tap("enter")
    wait(interval)


def do_next(interval: float) -> None:
    """方向键 → 看下一张"""
    tap("right")
    wait(interval)


# ---------------------------------------------------------------- 交互与参数

def ask_count(default_note: str = "直接回车＝一直存到最后一张"):
    """返回张数；返回 None 表示“存到最后一张”"""
    try:
        raw = input("要处理多少张？（{}）：".format(default_note)).strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        print("  输入不是整数，按“存到最后一张”处理")
        return None
    return value if value > 0 else None


def ask_int(text: str, default: int) -> int:
    try:
        raw = input("{}（默认 {}）：".format(text, default)).strip()
    except (EOFError, KeyboardInterrupt):
        return default
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        print("  输入不是整数，按默认 {} 处理".format(default))
        return default


def ask_folder():
    """返回保存目录 Path，留空则返回 None（不做末尾检测）"""
    try:
        raw = input("图片另存到哪个文件夹？（用于判断是否已到最后一张，留空＝不检测）：").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    raw = raw.strip('"').strip("'")
    if not raw:
        return None
    folder = Path(os.path.expandvars(os.path.expanduser(raw)))
    if folder.is_dir():
        return folder
    print("  目录不存在，已跳过末尾检测：{}".format(folder))
    return None


def parse_args():
    p = argparse.ArgumentParser(add_help=True)
    p.add_argument("--count", type=int, default=None, help="处理张数；不给 = 一直存到最后一张")
    p.add_argument("--start", type=int, default=None, help="起始编号，默认 1")
    p.add_argument("--step", type=int, default=None, help="每张编号递增多少，默认 1；填 0 表示不递增")
    p.add_argument("--interval", type=float, default=None, help="动作间隔秒数，默认 1")
    p.add_argument("--digits", type=int, default=4, help="编号位数，默认 4（0001）")
    p.add_argument("--prefix", type=str, default="", help="文件名前缀，可留空")
    p.add_argument("--mode", choices=["paste", "type"], default="paste",
                   help="输入文件名方式：paste=剪贴板粘贴（推荐，不受输入法影响），type=模拟逐字键入")
    p.add_argument("--dir", type=str, default=None, help="图片保存目录，用于判断是否已到末尾")
    p.add_argument("--max", type=int, default=300, help="“存到最后一张”模式的安全上限，默认 300 张")
    p.add_argument("--delay", type=float, default=3, help="开始前倒计时秒数，默认 3")
    p.add_argument("--dry-run", action="store_true", help="演练模式：只打印动作，不真的按键")
    return p.parse_args()


def main():
    global DRY_RUN
    init_console()
    args = parse_args()
    DRY_RUN = args.dry_run

    print("=" * 62)
    print(" 批量另存图片 · 自动按键助手")
    print(" 动作：Ctrl+S → 输入文件名 → 回车 → →（下一张）")
    print(" 停止：处理完指定张数 / 检测到最后一张 / 按 F12")
    print("=" * 62)

    # 1. 张数
    count = args.count
    if count is None and not args.dry_run:
        count = ask_count()
    elif count is None:
        count = None
    if count is not None and count <= 0:
        print("张数必须大于 0，已退出。")
        return

    # 2. 起始编号 / 递增
    start = args.start if args.start is not None else (
        1 if args.dry_run else ask_int("从第几号开始", 1))
    if args.step is not None:
        step = args.step
    elif args.dry_run:
        step = 1
    else:
        step = 1
        try:
            ans = input("编号是否逐张递增（1=递增，0=固定不变，默认 1）：").strip()
            if ans:
                step = 0 if ans in ("0", "n", "N", "否") else 1
        except (EOFError, KeyboardInterrupt):
            pass
    interval = args.interval if args.interval is not None else 1.0

    # 3. 保存目录（只在需要判断末尾时用得上）
    if args.dir:
        folder = Path(os.path.expandvars(os.path.expanduser(args.dir)))
        if not folder.is_dir():
            print("目录不存在，已跳过末尾检测：{}".format(folder))
            folder = None
    else:
        folder = None if args.dry_run else ask_folder()

    detect = folder is not None and not DRY_RUN
    if count:
        rounds = count
    elif DRY_RUN:
        rounds = 3           # 演练模式只演示 3 轮，避免空跑 300 次
    else:
        rounds = args.max

    # 备份剪贴板，结束时还原
    old_clip = None
    if not DRY_RUN:
        try:
            old_clip = pyperclip.paste()
        except Exception:
            old_clip = None

    print()
    if count:
        print("将处理 {} 张，编号从 {} 开始，{}，动作间隔 {:.1f} 秒。".format(
            count, str(start).zfill(args.digits),
            "逐张递增" if step else "保持固定", interval))
    else:
        print("将一直存到最后一张（上限 {} 张），编号从 {} 开始，{}，动作间隔 {:.1f} 秒。".format(
            rounds, str(start).zfill(args.digits),
            "逐张递增" if step else "保持固定", interval))
    if detect:
        print("末尾检测：开（目录 {}）—— 连续 3 张内容相同即视为到最后一张".format(folder))
        seen = {str(p) for p in list_images(folder)}
    else:
        print("末尾检测：关（没指定保存目录，或处于演练模式）")
        seen = set()
    print("请现在切换到图片窗口，并让鼠标/键盘保持不动……")

    history = []        # [(path, fingerprint), ...]
    fail_streak = 0
    reason = ""
    done = 0

    try:
        for i in range(int(args.delay), 0, -1):
            print("  {} 秒后开始".format(i))
            wait(1.0)
        print("开始！")

        for i in range(rounds):
            num = start + i * step
            filename = "{}{}".format(args.prefix, str(num).zfill(args.digits))
            do_save(filename, interval, args.mode)
            done = i + 1
            tag = "[{}/{}]".format(done, count) if count else "[{}]".format(done)

            if detect:
                newest = scan_new_image(folder, seen)
                if newest is None:
                    fail_streak += 1
                    print("  {} 没检测到新文件（连续 {} 次）".format(tag, fail_streak))
                    if fail_streak >= 3:
                        reason = "连续 3 次没有检测到新文件，可能另存对话框未正常完成"
                        break
                    do_next(interval)
                    continue

                fail_streak = 0
                seen.add(str(newest))
                fp = image_fingerprint(newest)
                history.append((newest, fp))
                print("  {} 已保存 {}".format(tag, newest.name))

                if (len(history) >= 3 and fp
                        and history[-2][1] == fp and history[-3][1] == fp):
                    # 三张一模一样 → 已经翻不动了，删掉多存的两张
                    keep = history[-3][0]
                    removed = []
                    for dup, _ in history[-2:]:
                        try:
                            dup.unlink()
                            removed.append(dup.name)
                        except OSError as e:
                            print("     删除失败 {}：{}".format(dup.name, e))
                    reason = "连续 3 张内容相同，判定已到最后一张"
                    print("  保留 {}，已删除重复多存的：{}".format(
                        keep.name, "、".join(removed) if removed else "（无）"))
                    break
            else:
                print("  {} 已保存 {}.<图片格式>".format(tag, filename))

            do_next(interval)

    except StopRequest:
        reason = "已手动停止（F12）"
    except pyautogui.FailSafeException:
        reason = "已停止（鼠标触发了左上角安全区）"
    except KeyboardInterrupt:
        reason = "已中断（Ctrl+C）"
    finally:
        if old_clip:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass

    print()
    if reason.startswith("连续 3 张"):
        print("已到最后一张：{}，实际保留 {} 张。".format(reason, max(done - 2, 0)))
    elif count and done >= count and not reason:
        print("全部完成，共处理 {} 张。".format(done))
    elif reason:
        print("已停止：{}（共处理 {} 张）".format(reason, done))
    else:
        print("已停止，共处理 {} 张。".format(done))

    try:
        input("\n按回车键退出……")
    except (EOFError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("\n出错了：{}".format(e))
        try:
            input("按回车键退出……")
        except Exception:
            pass
        sys.exit(1)
