Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Collections.Generic;

public class UInput
{
    [StructLayout(LayoutKind.Sequential)]
    public struct MOUSEINPUT
    {
        public int dx; public int dy; public uint mouseData; public uint dwFlags;
        public uint time; public IntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct KEYBDINPUT
    {
        public ushort wVk; public ushort wScan; public uint dwFlags;
        public uint time; public IntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct HARDWAREINPUT
    {
        public uint uMsg; public ushort wParamL; public ushort wParamH;
    }

    [StructLayout(LayoutKind.Explicit)]
    public struct InputUnion
    {
        [FieldOffset(0)] public MOUSEINPUT mi;
        [FieldOffset(0)] public KEYBDINPUT ki;
        [FieldOffset(0)] public HARDWAREINPUT hi;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT
    {
        public uint type;
        public InputUnion U;
    }

    [DllImport("user32.dll", SetLastError = true)]
    public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

    const uint INPUT_KEYBOARD = 1;
    const uint KEYEVENTF_KEYUP = 0x0002;
    const uint KEYEVENTF_UNICODE = 0x0004;

    static INPUT UniChar(char c, bool up)
    {
        INPUT i = new INPUT();
        i.type = INPUT_KEYBOARD;
        i.U.ki.wVk = 0;
        i.U.ki.wScan = c;
        i.U.ki.dwFlags = KEYEVENTF_UNICODE | (up ? KEYEVENTF_KEYUP : 0);
        i.U.ki.time = 0;
        i.U.ki.dwExtraInfo = IntPtr.Zero;
        return i;
    }

    static INPUT EnterKey(bool up)
    {
        INPUT i = new INPUT();
        i.type = INPUT_KEYBOARD;
        i.U.ki.wVk = 0x0D;
        i.U.ki.wScan = 0x1C;
        i.U.ki.dwFlags = up ? KEYEVENTF_KEYUP : 0;
        i.U.ki.time = 0;
        i.U.ki.dwExtraInfo = IntPtr.Zero;
        return i;
    }

    public static int TypeText(string text)
    {
        List<INPUT> list = new List<INPUT>();
        foreach (char c in text)
        {
            if (c == '\r') continue;
            if (c == '\n')
            {
                list.Add(EnterKey(false));
                list.Add(EnterKey(true));
                continue;
            }
            list.Add(UniChar(c, false));
            list.Add(UniChar(c, true));
        }

        int sent = 0;
        int chunk = 200;
        for (int pos = 0; pos < list.Count; pos += chunk)
        {
            int n = Math.Min(chunk, list.Count - pos);
            INPUT[] arr = new INPUT[n];
            list.CopyTo(pos, arr, 0, n);
            sent += (int)SendInput((uint)n, arr, Marshal.SizeOf(typeof(INPUT)));
        }
        return sent;
    }
}
"@
