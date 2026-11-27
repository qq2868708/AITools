using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.Runtime.InteropServices;

// Runs outside Codex. No binary patches, injection, registry changes, or badge
// replacement: Electron continues to own its ITaskbarList overlay on each HWND.
public sealed class CodexTaskbarIdentity : IDisposable
{
    [StructLayout(LayoutKind.Sequential)]
    private struct PropertyKey
    {
        public Guid Format;
        public uint Id;
        public PropertyKey(uint id) { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"); Id = id; }
    }

    [StructLayout(LayoutKind.Explicit, Size = 24)]
    private struct PropertyValue
    {
        [FieldOffset(0)] public ushort Type;
        [FieldOffset(8)] public IntPtr Pointer;
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IPropertyStore
    {
        [PreserveSig] int GetCount(out uint count);
        [PreserveSig] int GetAt(uint index, out PropertyKey key);
        [PreserveSig] int GetValue(ref PropertyKey key, out PropertyValue value);
        [PreserveSig] int SetValue(ref PropertyKey key, ref PropertyValue value);
        [PreserveSig] int Commit();
    }

    private delegate bool EnumWindowCallback(IntPtr hwnd, IntPtr context);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumWindowCallback callback, IntPtr context);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr hwnd, uint command);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint message, UIntPtr parameter, IntPtr value, uint flags, uint milliseconds, out UIntPtr result);
    [DllImport("shell32.dll", PreserveSig = true)]
    private static extern int SHGetPropertyStoreForWindow(IntPtr hwnd, ref Guid iid, out IPropertyStore store);
    [DllImport("ole32.dll")] private static extern int PropVariantClear(ref PropertyValue value);

    // Keep icons alive for the lifetime of the watcher; WM_SETICON does not copy
    // ownership. Cache a 16px and a 32px icon for each installed preset.
    private readonly Dictionary<string, Icon> icons = new Dictionary<string, Icon>();

    private static IPropertyStore Store(IntPtr hwnd)
    {
        Guid iid = typeof(IPropertyStore).GUID;
        IPropertyStore store;
        Check(SHGetPropertyStoreForWindow(hwnd, ref iid, out store), "Open window property store");
        return store;
    }

    private static void Check(int result, string operation)
    {
        if (result < 0) throw new COMException(operation + " failed (0x" + result.ToString("X8") + ")", result);
    }

    private static string Read(IPropertyStore store, uint id)
    {
        PropertyKey key = new PropertyKey(id);
        PropertyValue value;
        Check(store.GetValue(ref key, out value), "Read property " + id);
        try { return value.Type == 31 ? Marshal.PtrToStringUni(value.Pointer) : ""; }
        finally { PropVariantClear(ref value); }
    }

    private static bool Write(IPropertyStore store, uint id, string text)
    {
        if (Read(store, id) == text) return false;
        PropertyKey key = new PropertyKey(id);
        PropertyValue value = new PropertyValue { Type = 31, Pointer = Marshal.StringToCoTaskMemUni(text) };
        try { Check(store.SetValue(ref key, ref value), "Write property " + id); }
        finally { PropVariantClear(ref value); }
        return true;
    }

    public static string ReadAppId(IntPtr hwnd)
    {
        IPropertyStore store = Store(hwnd);
        try { return Read(store, 5); }
        finally { Marshal.ReleaseComObject(store); }
    }

    public static IntPtr ReadIcon(IntPtr hwnd, bool small)
    {
        UIntPtr result;
        if (SendMessageTimeout(hwnd, 0x7F, new UIntPtr(small ? 0u : 1u), IntPtr.Zero, 2, 300, out result) == IntPtr.Zero)
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Window icon query timed out");
        return new IntPtr(unchecked((long)result.ToUInt64()));
    }

    private Icon Preset(string path, int size)
    {
        Icon cached;
        string key = path + ":" + size;
        if (icons.TryGetValue(key, out cached)) return cached;
        cached = new Icon(path, size, size);
        icons.Add(key, cached);
        return cached;
    }

    public int Apply(int processId, string appId, string path, string name, string relaunch)
    {
        Icon largeIcon = Preset(path, 32);
        Icon smallIcon = Preset(path, 16);
        List<IntPtr> windows = new List<IntPtr>();
        EnumWindows(delegate(IntPtr hwnd, IntPtr context) {
            uint owner;
            GetWindowThreadProcessId(hwnd, out owner);
            if (owner == (uint)processId && IsWindowVisible(hwnd) && GetWindow(hwnd, 4) == IntPtr.Zero)
                windows.Add(hwnd);
            return true;
        }, IntPtr.Zero);
        foreach (IntPtr hwnd in windows)
        {
            IPropertyStore store = Store(hwnd);
            try
            {
                bool changed = Write(store, 5, appId);
                changed |= Write(store, 2, relaunch);
                changed |= Write(store, 3, path + ",0");
                changed |= Write(store, 4, "Codex - " + name);
                if (changed) Check(store.Commit(), "Commit window properties");
            }
            finally { Marshal.ReleaseComObject(store); }
            for (uint size = 0; size < 2; size++)
            {
                Icon icon = size == 0 ? smallIcon : largeIcon;
                if (ReadIcon(hwnd, size == 0) == icon.Handle) continue;
                UIntPtr result;
                if (SendMessageTimeout(hwnd, 0x80, new UIntPtr(size), icon.Handle, 2, 300, out result) == IntPtr.Zero)
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Window icon update timed out");
            }
        }
        return windows.Count;
    }

    public void Dispose()
    {
        foreach (Icon icon in icons.Values) icon.Dispose();
        icons.Clear();
    }
}
