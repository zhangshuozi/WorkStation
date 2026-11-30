"""Windows 上隐藏子进程的控制台。

出题工作台用 pythonw 启动，自己没有控制台。这时再启动 python / g++ / java / cmd，
系统会给每个子进程新开一个黑色窗口。校验要一组测例开一次，API 出题要一条命令开一次，
窗口就会一直闪，把正在做别的事的人打断。
"""
import os
import subprocess


def hidden_kwargs():
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    return {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": si}
