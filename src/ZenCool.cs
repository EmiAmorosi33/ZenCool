using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Globalization;
using System.IO;
using System.IO.Pipes;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using AsusSystemAnalysis;

namespace ZenCoolApp
{
    public enum FanMode
    {
        Auto = 0,
        Manual = 1,
        Curve = 2
    }

    public struct CurvePoint : IComparable<CurvePoint>
    {
        public int Temp;
        public int Percent;

        public CurvePoint(int temp, int percent)
        {
            Temp = Math.Max(30, Math.Min(100, temp));
            Percent = Math.Max(0, Math.Min(100, percent));
        }

        public int CompareTo(CurvePoint other)
        {
            return Temp.CompareTo(other.Temp);
        }
    }

    public class CurveProfile
    {
        public string Name;
        public List<CurvePoint> Points;

        public CurveProfile(string name, List<CurvePoint> points)
        {
            Name = SanitizeName(name);
            Points = points ?? Program.DefaultCurve();
            Points.Sort();
        }

        public CurveProfile Clone()
        {
            return new CurveProfile(Name, new List<CurvePoint>(Points));
        }

        public static string SanitizeName(string name)
        {
            if (string.IsNullOrEmpty(name)) return "Perfil";
            string clean = name.Replace("|", "").Replace(";", "").Replace("=", "").Replace("\r", "").Replace("\n", "").Trim();
            return string.IsNullOrEmpty(clean) ? "Perfil" : clean;
        }
    }

    static class Program
    {
        private const string PipeName = "ZenCoolTrayPipe";
        private const string MutexName = "Global\\ZenCoolSingleInstance";
        private const string ShowEventName = "ZenCoolShowPopupEvent";

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length > 0 && args[0].Equals("--service", StringComparison.OrdinalIgnoreCase))
            {
                ServiceBase.Run(new FanControlService());
                return 0;
            }

            try { SetProcessDPIAware(); } catch { }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool createdNew;
            using (Mutex mutex = new Mutex(true, MutexName, out createdNew))
            {
                if (!createdNew)
                {
                    try
                    {
                        using (EventWaitHandle showEvt = EventWaitHandle.OpenExisting(ShowEventName))
                        {
                            showEvt.Set();
                        }
                    }
                    catch { }
                    return 0;
                }

                Application.Run(new TrayAppContext());
            }

            return 0;
        }

        public static string SendPipeCommand(string command, int timeoutMs)
        {
            using (NamedPipeClientStream client = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut))
            {
                client.Connect(timeoutMs);
                byte[] reqBytes = Encoding.UTF8.GetBytes(command + "\n");
                client.Write(reqBytes, 0, reqBytes.Length);
                client.Flush();

                using (StreamReader reader = new StreamReader(client, Encoding.UTF8))
                {
                    return reader.ReadLine() ?? "";
                }
            }
        }

        public static List<CurvePoint> DefaultCurve()
        {
            return new List<CurvePoint>
            {
                new CurvePoint(40, 0),
                new CurvePoint(55, 30),
                new CurvePoint(70, 65),
                new CurvePoint(85, 100)
            };
        }

        public static List<CurvePoint> Max75Curve()
        {
            return new List<CurvePoint>
            {
                new CurvePoint(45, 0),
                new CurvePoint(55, 22),
                new CurvePoint(64, 45),
                new CurvePoint(69, 70),
                new CurvePoint(73, 92),
                new CurvePoint(75, 100)
            };
        }

        public static List<CurveProfile> DefaultProfiles(List<CurvePoint> existingCurve)
        {
            return new List<CurveProfile>
            {
                new CurveProfile("Mi Curva", existingCurve ?? DefaultCurve()),
                new CurveProfile("Máx. 75 °C", Max75Curve())
            };
        }

        public static string SerializeCurve(List<CurvePoint> pts)
        {
            List<CurvePoint> sorted = new List<CurvePoint>(pts);
            sorted.Sort();
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < sorted.Count; i++)
            {
                if (i > 0) sb.Append(",");
                sb.Append(sorted[i].Temp);
                sb.Append(":");
                sb.Append(sorted[i].Percent);
            }
            return sb.ToString();
        }

        public static List<CurvePoint> ParseCurve(string raw)
        {
            List<CurvePoint> pts = new List<CurvePoint>();
            if (!string.IsNullOrEmpty(raw))
            {
                string[] parts = raw.Split(',');
                for (int i = 0; i < parts.Length; i++)
                {
                    string[] kv = parts[i].Split(':');
                    int t, p;
                    if (kv.Length == 2 &&
                        int.TryParse(kv[0].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out t) &&
                        int.TryParse(kv[1].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out p))
                    {
                        pts.Add(new CurvePoint(t, p));
                    }
                }
            }
            if (pts.Count < 2)
            {
                return DefaultCurve();
            }
            pts.Sort();
            return pts;
        }

        public static string SerializeProfiles(List<CurveProfile> profiles)
        {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < profiles.Count; i++)
            {
                if (i > 0) sb.Append(";");
                sb.Append(CurveProfile.SanitizeName(profiles[i].Name));
                sb.Append("=");
                sb.Append(SerializeCurve(profiles[i].Points));
            }
            return sb.ToString();
        }

        public static List<CurveProfile> ParseProfiles(string raw)
        {
            List<CurveProfile> list = new List<CurveProfile>();
            if (!string.IsNullOrEmpty(raw))
            {
                string[] items = raw.Split(';');
                for (int i = 0; i < items.Length; i++)
                {
                    int eq = items[i].IndexOf('=');
                    if (eq > 0)
                    {
                        string name = items[i].Substring(0, eq);
                        string ptsRaw = items[i].Substring(eq + 1);
                        list.Add(new CurveProfile(name, ParseCurve(ptsRaw)));
                    }
                }
            }
            if (list.Count == 0)
            {
                return DefaultProfiles(null);
            }
            return list;
        }

        public static int EvaluateCurve(List<CurvePoint> pts, int temp)
        {
            if (pts == null || pts.Count == 0) return 0;
            if (temp <= pts[0].Temp) return pts[0].Percent;
            int last = pts.Count - 1;
            if (temp >= pts[last].Temp) return pts[last].Percent;

            for (int i = 0; i < last; i++)
            {
                CurvePoint a = pts[i];
                CurvePoint b = pts[i + 1];
                if (temp >= a.Temp && temp <= b.Temp)
                {
                    if (b.Temp == a.Temp) return b.Percent;
                    double ratio = (double)(temp - a.Temp) / (b.Temp - a.Temp);
                    return (int)Math.Round(a.Percent + ratio * (b.Percent - a.Percent));
                }
            }
            return pts[last].Percent;
        }
    }

    // =========================================================================
    // Windows Service (NT AUTHORITY\SYSTEM)
    // =========================================================================
    class FanControlService : ServiceBase
    {
        private const string PipeName = "ZenCoolTrayPipe";
        private Thread _pipeThread;
        private Thread _curveThread;
        private volatile bool _running;
        private readonly object _lock = new object();

        private string _configPath;
        private FanMode _mode = FanMode.Auto;
        private int _manualPercent = 50;
        private int _appliedPercent = 0;
        private int _activeProfileIndex = 0;
        private List<CurveProfile> _profiles = Program.DefaultProfiles(null);
        private DateTime _lastCurveApply = DateTime.MinValue;

        public FanControlService()
        {
            ServiceName = "ZenCoolService";
            CanStop = true;
            CanShutdown = true;
        }

        protected override void OnStart(string[] args)
        {
            string exeDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            if (!string.IsNullOrEmpty(exeDir))
            {
                Directory.SetCurrentDirectory(exeDir);
                _configPath = Path.Combine(exeDir, "config.txt");
            }
            else
            {
                _configPath = "config.txt";
            }

            try { AsusWinIO64.InitializeWinIo(); } catch { }

            LoadConfig();
            ApplyCurrentMode(true);

            _running = true;
            _pipeThread = new Thread(PipeServerLoop);
            _pipeThread.IsBackground = true;
            _pipeThread.Start();

            _curveThread = new Thread(CurveControlLoop);
            _curveThread.IsBackground = true;
            _curveThread.Start();
        }

        protected override void OnStop()
        {
            StopService();
        }

        protected override void OnShutdown()
        {
            StopService();
        }

        private void StopService()
        {
            _running = false;
            try
            {
                using (NamedPipeClientStream dummy = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut))
                {
                    dummy.Connect(300);
                }
            }
            catch { }

            lock (_lock)
            {
                try { ApplyAutoHardware(); } catch { }
                try { AsusWinIO64.ShutdownWinIo(); } catch { }
            }
        }

        private List<CurvePoint> ActiveCurve()
        {
            if (_profiles == null || _profiles.Count == 0)
            {
                _profiles = Program.DefaultProfiles(null);
            }
            if (_activeProfileIndex < 0 || _activeProfileIndex >= _profiles.Count)
            {
                _activeProfileIndex = 0;
            }
            return _profiles[_activeProfileIndex].Points;
        }

        private void LoadConfig()
        {
            try
            {
                if (!File.Exists(_configPath))
                {
                    SaveConfig();
                    return;
                }

                string[] lines = File.ReadAllLines(_configPath, Encoding.UTF8);
                string legacyCurve = null;
                bool hasProfiles = false;

                for (int i = 0; i < lines.Length; i++)
                {
                    string line = lines[i].Trim();
                    if (line.StartsWith("mode="))
                    {
                        int m;
                        if (int.TryParse(line.Substring(5), out m) && m >= 0 && m <= 2)
                            _mode = (FanMode)m;
                    }
                    else if (line.StartsWith("manual="))
                    {
                        int p;
                        if (int.TryParse(line.Substring(7), out p))
                            _manualPercent = Math.Max(0, Math.Min(100, p));
                    }
                    else if (line.StartsWith("activeProfile="))
                    {
                        int idx;
                        if (int.TryParse(line.Substring(14), out idx))
                            _activeProfileIndex = idx;
                    }
                    else if (line.StartsWith("profiles="))
                    {
                        _profiles = Program.ParseProfiles(line.Substring(9));
                        hasProfiles = true;
                    }
                    else if (line.StartsWith("curve="))
                    {
                        legacyCurve = line.Substring(6);
                    }
                }

                if (!hasProfiles)
                {
                    List<CurvePoint> migrated = legacyCurve != null ? Program.ParseCurve(legacyCurve) : Program.DefaultCurve();
                    _profiles = Program.DefaultProfiles(migrated);
                    _activeProfileIndex = 0;
                    SaveConfig();
                }
                else
                {
                    if (_activeProfileIndex < 0 || _activeProfileIndex >= _profiles.Count)
                        _activeProfileIndex = 0;
                }
            }
            catch { }
        }

        private void SaveConfig()
        {
            try
            {
                string content = string.Format(
                    "mode={0}\r\nmanual={1}\r\nactiveProfile={2}\r\nprofiles={3}\r\n",
                    (int)_mode,
                    _manualPercent,
                    _activeProfileIndex,
                    Program.SerializeProfiles(_profiles));
                File.WriteAllText(_configPath, content, Encoding.UTF8);
            }
            catch { }
        }

        private void ApplyAutoHardware()
        {
            int count = AsusWinIO64.HealthyTable_FanCounts();
            for (byte i = 0; i < count; i++)
            {
                AsusWinIO64.HealthyTable_SetFanIndex(i);
                AsusWinIO64.HealthyTable_SetFanTestMode((char)0);
            }
            _appliedPercent = 0;
        }

        private void ApplyManualHardware(int pct)
        {
            int clamped = Math.Max(0, Math.Min(100, pct));
            short duty = (short)Math.Round(clamped * 255.0 / 100.0);
            int count = AsusWinIO64.HealthyTable_FanCounts();
            for (byte i = 0; i < count; i++)
            {
                AsusWinIO64.HealthyTable_SetFanIndex(i);
                AsusWinIO64.HealthyTable_SetFanTestMode((char)1);
                AsusWinIO64.HealthyTable_SetFanPwmDuty(duty);
            }
            _appliedPercent = clamped;
        }

        private void ApplyCurrentMode(bool force)
        {
            lock (_lock)
            {
                try
                {
                    if (_mode == FanMode.Auto)
                    {
                        ApplyAutoHardware();
                    }
                    else if (_mode == FanMode.Manual)
                    {
                        ApplyManualHardware(_manualPercent);
                    }
                    else if (_mode == FanMode.Curve)
                    {
                        ulong temp = AsusWinIO64.Thermal_Read_Cpu_Temperature();
                        int target = Program.EvaluateCurve(ActiveCurve(), (int)temp);
                        double elapsed = (DateTime.UtcNow - _lastCurveApply).TotalSeconds;
                        bool shouldUpdate = force
                            || (target > _appliedPercent && (target - _appliedPercent >= 2 || elapsed >= 1.0))
                            || (target < _appliedPercent && (_appliedPercent - target >= 3 || elapsed >= 2.5));
                        if (shouldUpdate)
                        {
                            ApplyManualHardware(target);
                            _lastCurveApply = DateTime.UtcNow;
                        }
                    }
                }
                catch { }
            }
        }

        private void CurveControlLoop()
        {
            while (_running)
            {
                Thread.Sleep(500);
                if (!_running) break;
                if (_mode == FanMode.Curve)
                {
                    ApplyCurrentMode(false);
                }
            }
        }

        private void PipeServerLoop()
        {
            PipeSecurity ps = new PipeSecurity();
            SecurityIdentifier authUsers = new SecurityIdentifier(WellKnownSidType.AuthenticatedUserSid, null);
            SecurityIdentifier systemSid = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
            ps.AddAccessRule(new PipeAccessRule(authUsers, PipeAccessRights.ReadWrite, AccessControlType.Allow));
            ps.AddAccessRule(new PipeAccessRule(systemSid, PipeAccessRights.FullControl, AccessControlType.Allow));

            while (_running)
            {
                NamedPipeServerStream server = null;
                try
                {
                    server = new NamedPipeServerStream(
                        PipeName,
                        PipeDirection.InOut,
                        4,
                        PipeTransmissionMode.Byte,
                        PipeOptions.None,
                        1024,
                        1024,
                        ps);

                    server.WaitForConnection();
                    if (!_running) break;

                    using (StreamReader reader = new StreamReader(server, Encoding.UTF8, false, 1024, true))
                    using (StreamWriter writer = new StreamWriter(server, Encoding.UTF8, 1024, true))
                    {
                        string line = reader.ReadLine();
                        string response = HandleCommand(line);
                        writer.WriteLine(response);
                        writer.Flush();
                    }
                }
                catch
                {
                    Thread.Sleep(100);
                }
                finally
                {
                    if (server != null)
                    {
                        try { server.Dispose(); } catch { }
                    }
                }
            }
        }

        private string HandleCommand(string cmd)
        {
            if (string.IsNullOrEmpty(cmd)) return "ERR empty";
            cmd = cmd.Trim();

            lock (_lock)
            {
                try
                {
                    if (cmd == "PING")
                    {
                        return "OK";
                    }
                    else if (cmd == "STATUS")
                    {
                        ulong temp = AsusWinIO64.Thermal_Read_Cpu_Temperature();
                        int count = AsusWinIO64.HealthyTable_FanCounts();
                        int rpm = 0;
                        if (count > 0)
                        {
                            AsusWinIO64.HealthyTable_SetFanIndex(0);
                            rpm = AsusWinIO64.HealthyTable_FanRPM();
                        }
                        return string.Format("OK|{0}|{1}|{2}|{3}|{4}|{5}|{6}",
                            temp,
                            rpm,
                            (int)_mode,
                            _manualPercent,
                            _appliedPercent,
                            _activeProfileIndex,
                            Program.SerializeProfiles(_profiles));
                    }
                    else if (cmd == "AUTO" || cmd == "MODE AUTO")
                    {
                        _mode = FanMode.Auto;
                        ApplyAutoHardware();
                        SaveConfig();
                        return "OK";
                    }
                    else if (cmd == "MODE CURVE")
                    {
                        _mode = FanMode.Curve;
                        ApplyCurrentMode(true);
                        SaveConfig();
                        return "OK";
                    }
                    else if (cmd.StartsWith("MODE MANUAL ") || cmd.StartsWith("SET "))
                    {
                        string arg = cmd.StartsWith("MODE MANUAL ") ? cmd.Substring(12) : cmd.Substring(4);
                        int pct;
                        if (int.TryParse(arg.Trim(), out pct))
                        {
                            _manualPercent = Math.Max(0, Math.Min(100, pct));
                            _mode = FanMode.Manual;
                            ApplyManualHardware(_manualPercent);
                            SaveConfig();
                            return "OK";
                        }
                        return "ERR invalid_percent";
                    }
                    else if (cmd.StartsWith("SET_PROFILE "))
                    {
                        int idx;
                        if (int.TryParse(cmd.Substring(12).Trim(), out idx))
                        {
                            if (idx >= 0 && idx < _profiles.Count)
                            {
                                _activeProfileIndex = idx;
                                _mode = FanMode.Curve;
                                ApplyCurrentMode(true);
                                SaveConfig();
                                return "OK";
                            }
                        }
                        return "ERR invalid_profile";
                    }
                    else if (cmd.StartsWith("SAVE_PROFILES "))
                    {
                        string payload = cmd.Substring(14).Trim();
                        int sep = payload.IndexOf('|');
                        if (sep > 0)
                        {
                            int idx;
                            if (int.TryParse(payload.Substring(0, sep), out idx))
                            {
                                _profiles = Program.ParseProfiles(payload.Substring(sep + 1));
                                _activeProfileIndex = Math.Max(0, Math.Min(_profiles.Count - 1, idx));
                                _mode = FanMode.Curve;
                                ApplyCurrentMode(true);
                                SaveConfig();
                                return "OK";
                            }
                        }
                        return "ERR invalid_profiles";
                    }
                }
                catch (Exception ex)
                {
                    return "ERR " + ex.Message;
                }
            }

            return "ERR unknown";
        }
    }

    // =========================================================================
    // System Tray Application Context
    // =========================================================================
    class TrayAppContext : ApplicationContext
    {
        private const string ShowEventName = "ZenCoolShowPopupEvent";
        private readonly NotifyIcon _trayIcon;
        private readonly FanPopupForm _popup;
        private readonly Icon _iconAuto;
        private readonly Icon _iconManual;
        private readonly Icon _iconCurve;
        private readonly EventWaitHandle _showEvent;
        private readonly Thread _signalThread;
        private volatile bool _exiting = false;

        public TrayAppContext()
        {
            _iconAuto = CreateFanIcon(Color.FromArgb(180, 188, 200), Color.FromArgb(220, 225, 235));
            _iconManual = CreateFanIcon(Color.FromArgb(56, 189, 248), Color.FromArgb(56, 189, 248));
            _iconCurve = CreateFanIcon(Color.FromArgb(52, 211, 153), Color.FromArgb(52, 211, 153));

            _popup = new FanPopupForm(OnStateChanged);

            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Renderer = new DarkMenuRenderer();
            menu.BackColor = Color.FromArgb(24, 24, 28);
            menu.ForeColor = Color.FromArgb(235, 238, 245);

            ToolStripMenuItem openItem = new ToolStripMenuItem("Abrir control");
            openItem.Click += delegate { ShowPopup(); };

            ToolStripMenuItem autoItem = new ToolStripMenuItem("Modo Automático");
            autoItem.Click += delegate { _popup.SetMode(FanMode.Auto); };

            ToolStripMenuItem curveItem = new ToolStripMenuItem("Modo Curva");
            curveItem.Click += delegate { _popup.SetMode(FanMode.Curve); };

            ToolStripMenuItem editCurveItem = new ToolStripMenuItem("Editar curvas...");
            editCurveItem.Click += delegate { _popup.OpenCurveEditor(); };

            ToolStripMenuItem exitItem = new ToolStripMenuItem("Salir");
            exitItem.Click += delegate { ExitApp(); };

            menu.Items.Add(openItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(autoItem);
            menu.Items.Add(curveItem);
            menu.Items.Add(editCurveItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(exitItem);

            _trayIcon = new NotifyIcon();
            _trayIcon.Icon = _iconAuto;
            _trayIcon.Text = "ZenCool";
            _trayIcon.ContextMenuStrip = menu;
            _trayIcon.Visible = true;
            _trayIcon.MouseUp += TrayIcon_MouseUp;

            bool created;
            _showEvent = new EventWaitHandle(false, EventResetMode.AutoReset, ShowEventName, out created);
            _signalThread = new Thread(ListenForShowSignal);
            _signalThread.IsBackground = true;
            _signalThread.Start();
        }

        private void ListenForShowSignal()
        {
            while (!_exiting)
            {
                if (_showEvent.WaitOne(500))
                {
                    if (_exiting) break;
                    try
                    {
                        _popup.BeginInvoke((MethodInvoker)delegate { ShowPopup(); });
                    }
                    catch { }
                }
            }
        }

        private void TrayIcon_MouseUp(object sender, MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
            {
                if (_popup.IsShowingOrVisible)
                {
                    _popup.HideAnimated();
                }
                else
                {
                    ShowPopup();
                }
            }
        }

        private void ShowPopup()
        {
            _popup.ShowNearTray();
        }

        private void OnStateChanged(FanMode mode, int percent, string profileName)
        {
            if (mode == FanMode.Manual)
            {
                _trayIcon.Icon = _iconManual;
                _trayIcon.Text = string.Format("ZenCool: Manual ({0}%)", percent);
            }
            else if (mode == FanMode.Curve)
            {
                _trayIcon.Icon = _iconCurve;
                _trayIcon.Text = string.Format("ZenCool: {0} ({1}%)", profileName, percent);
            }
            else
            {
                _trayIcon.Icon = _iconAuto;
                _trayIcon.Text = "ZenCool: Automático";
            }
        }

        private void ExitApp()
        {
            _exiting = true;
            try { _showEvent.Set(); } catch { }
            _trayIcon.Visible = false;
            _trayIcon.Dispose();
            _popup.Close();
            _popup.Dispose();
            Application.Exit();
        }

        [DllImport("user32.dll", CharSet = CharSet.Auto)]
        private static extern bool DestroyIcon(IntPtr handle);

        private static Icon CreateFanIcon(Color ringColor, Color bladeColor)
        {
            using (Bitmap bmp = new Bitmap(32, 32))
            using (Graphics g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.Clear(Color.Transparent);

                using (Pen ringPen = new Pen(ringColor, 2.2f))
                {
                    g.DrawEllipse(ringPen, 3, 3, 26, 26);
                }

                using (SolidBrush bladeBrush = new SolidBrush(bladeColor))
                {
                    for (int i = 0; i < 3; i++)
                    {
                        GraphicsState state = g.Save();
                        g.TranslateTransform(16, 16);
                        g.RotateTransform(i * 120f);
                        using (GraphicsPath path = new GraphicsPath())
                        {
                            path.AddBezier(0, -2, 6, -4, 9, -10, 2, -11);
                            path.AddBezier(2, -11, -2, -11, -3, -5, 0, -2);
                            g.FillPath(bladeBrush, path);
                        }
                        g.Restore(state);
                    }
                    g.FillEllipse(bladeBrush, 13.5f, 13.5f, 5f, 5f);
                }

                IntPtr hIcon = bmp.GetHicon();
                Icon icon = (Icon)Icon.FromHandle(hIcon).Clone();
                DestroyIcon(hIcon);
                return icon;
            }
        }
    }

    // =========================================================================
    // Animation Math Helpers (Frame-Rate Independent)
    // =========================================================================
    static class AnimMath
    {
        public static float Clamp01(float v)
        {
            if (v < 0f) return 0f;
            if (v > 1f) return 1f;
            return v;
        }

        public static float Lerp(float a, float b, float t)
        {
            return a + (b - a) * Clamp01(t);
        }

        public static float Damp(float current, float target, float lambda, float dt)
        {
            float factor = 1f - (float)Math.Exp(-lambda * dt);
            return current + (target - current) * factor;
        }

        public static float EaseOutCubic(float t)
        {
            t = Clamp01(t);
            float inv = 1f - t;
            return 1f - inv * inv * inv;
        }

        public static Color LerpColor(Color a, Color b, float t)
        {
            t = Clamp01(t);
            int ca = (int)Math.Round(a.A + (b.A - a.A) * t);
            int cr = (int)Math.Round(a.R + (b.R - a.R) * t);
            int cg = (int)Math.Round(a.G + (b.G - a.G) * t);
            int cb = (int)Math.Round(a.B + (b.B - a.B) * t);
            return Color.FromArgb(
                Math.Max(0, Math.Min(255, ca)),
                Math.Max(0, Math.Min(255, cr)),
                Math.Max(0, Math.Min(255, cg)),
                Math.Max(0, Math.Min(255, cb)));
        }
    }

    // =========================================================================
    // Joule-Inspired Modern Dark Flyout Popup
    // =========================================================================
    class FanPopupForm : Form
    {
        private readonly Action<FanMode, int, string> _onStateChanged;
        private readonly System.Windows.Forms.Timer _pollTimer;
        private readonly System.Windows.Forms.Timer _debounceTimer;
        private readonly System.Windows.Forms.Timer _animTimer;
        private readonly Stopwatch _animClock = new Stopwatch();
        private long _lastAnimMs = 0;
        private readonly float _scale;

        private FanMode _mode = FanMode.Auto;
        private int _manualPercent = 50;
        private int _appliedPercent = 0;
        private int _pendingManualSpeed = -1;
        private bool _serviceConnected = false;
        private ulong _cpuTemp = 0;
        private string _fanRpm = "0";
        private int _activeProfileIndex = 0;
        private List<CurveProfile> _profiles = Program.DefaultProfiles(null);
        private CurveEditorForm _editorForm;

        // Animation state
        private float _openProgress = 0f;
        private bool _isOpening = false;
        private bool _isClosing = false;
        private Point _targetLocation;
        private int _slideDirection = 1; // +1 slides up from bottom, -1 slides down from top
        private float _fanAngle = 0f;
        private float _fanAngularSpeed = 0f;
        private float _pulsePhase = 0f;
        private float _displayPercent = 50f;
        private Color _curAccent = Color.FromArgb(56, 189, 248);
        private Color _curFanColor = Color.FromArgb(195, 200, 210);
        private Color _curPillBg = Color.FromArgb(34, 35, 40);
        private Color _curPillText = Color.FromArgb(142, 144, 154);

        public bool IsShowingOrVisible
        {
            get { return Visible && !_isClosing; }
        }

        private readonly SegmentedModeBar _modeBar;
        private readonly ModernSlider _slider;
        private readonly MiniCurvePreview _curvePreview;
        private readonly Button _btnSwitchProfile;
        private readonly Button _btnEditCurve;
        private readonly Button _btnInstallService;

        private static readonly Color BgDark = Color.FromArgb(18, 18, 20);
        private static readonly Color BorderDark = Color.FromArgb(42, 42, 46);
        private static readonly Color CardBg = Color.FromArgb(28, 28, 32);
        private static readonly Color CardBorder = Color.FromArgb(44, 44, 50);
        private static readonly Color IconBoxBg = Color.FromArgb(42, 42, 48);
        private static readonly Color DividerColor = Color.FromArgb(36, 36, 40);
        private static readonly Color TextPrimary = Color.FromArgb(242, 244, 248);
        private static readonly Color TextMuted = Color.FromArgb(142, 144, 154);
        private static readonly Color AccentBlue = Color.FromArgb(56, 189, 248);
        private static readonly Color AccentGreen = Color.FromArgb(52, 211, 153);
        private static readonly Color AccentRed = Color.FromArgb(248, 113, 113);

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern IntPtr FindWindow(string lpClassName, string lpWindowName);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

        [StructLayout(LayoutKind.Sequential)]
        private struct RECT
        {
            public int Left;
            public int Top;
            public int Right;
            public int Bottom;
        }

        private const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
        private const int DWMWCP_ROUND = 2;

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ExStyle |= 0x00000080;
                return cp;
            }
        }

        private int S(int px) { return (int)Math.Round(px * _scale); }
        private float Sf(float px) { return px * _scale; }

        public FanPopupForm(Action<FanMode, int, string> onStateChanged)
        {
            _onStateChanged = onStateChanged;

            using (Graphics g = CreateGraphics())
            {
                _scale = g.DpiX / 96f;
            }
            if (_scale < 1f) _scale = 1f;

            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            ShowInTaskbar = false;
            TopMost = true;
            DoubleBuffered = true;
            BackColor = BgDark;
            Size = new Size(S(350), S(276));

            _modeBar = new SegmentedModeBar(_scale);
            _modeBar.Location = new Point(S(16), S(50));
            _modeBar.Size = new Size(S(318), S(34));
            _modeBar.ModeChanged += ModeBar_ModeChanged;
            Controls.Add(_modeBar);

            _slider = new ModernSlider(_scale);
            _slider.Location = new Point(S(30), S(166));
            _slider.Size = new Size(S(290), S(26));
            _slider.Value = _manualPercent;
            _slider.ValueChanged += Slider_ValueChanged;
            Controls.Add(_slider);

            _curvePreview = new MiniCurvePreview(_scale);
            _curvePreview.Location = new Point(S(30), S(158));
            _curvePreview.Size = new Size(S(130), S(40));
            _curvePreview.Click += delegate { OpenCurveEditor(); };
            _curvePreview.Visible = false;
            Controls.Add(_curvePreview);

            _btnSwitchProfile = new Button();
            _btnSwitchProfile.Text = "Mi Curva ▾";
            _btnSwitchProfile.FlatStyle = FlatStyle.Flat;
            _btnSwitchProfile.FlatAppearance.BorderSize = 1;
            _btnSwitchProfile.FlatAppearance.BorderColor = Color.FromArgb(46, 86, 72);
            _btnSwitchProfile.BackColor = Color.FromArgb(20, 46, 38);
            _btnSwitchProfile.ForeColor = AccentGreen;
            _btnSwitchProfile.Font = new Font("Segoe UI Semibold", 8f, FontStyle.Bold);
            _btnSwitchProfile.Location = new Point(S(168), S(164));
            _btnSwitchProfile.Size = new Size(S(86), S(28));
            _btnSwitchProfile.Cursor = Cursors.Hand;
            _btnSwitchProfile.Visible = false;
            _btnSwitchProfile.Click += BtnSwitchProfile_Click;
            Controls.Add(_btnSwitchProfile);

            _btnEditCurve = new Button();
            _btnEditCurve.Text = "Editar";
            _btnEditCurve.FlatStyle = FlatStyle.Flat;
            _btnEditCurve.FlatAppearance.BorderSize = 1;
            _btnEditCurve.FlatAppearance.BorderColor = Color.FromArgb(58, 62, 74);
            _btnEditCurve.BackColor = Color.FromArgb(38, 40, 48);
            _btnEditCurve.ForeColor = TextPrimary;
            _btnEditCurve.Font = new Font("Segoe UI Semibold", 8f, FontStyle.Bold);
            _btnEditCurve.Location = new Point(S(260), S(164));
            _btnEditCurve.Size = new Size(S(60), S(28));
            _btnEditCurve.Cursor = Cursors.Hand;
            _btnEditCurve.Visible = false;
            _btnEditCurve.Click += delegate { OpenCurveEditor(); };
            Controls.Add(_btnEditCurve);

            _btnInstallService = new Button();
            _btnInstallService.Text = "Activar servicio (1 clic)";
            _btnInstallService.FlatStyle = FlatStyle.Flat;
            _btnInstallService.FlatAppearance.BorderSize = 0;
            _btnInstallService.BackColor = Color.FromArgb(220, 38, 38);
            _btnInstallService.ForeColor = Color.White;
            _btnInstallService.Font = new Font("Segoe UI Semibold", 8.5f, FontStyle.Bold);
            _btnInstallService.Location = new Point(S(198), S(232));
            _btnInstallService.Size = new Size(S(134), S(28));
            _btnInstallService.Visible = false;
            _btnInstallService.Cursor = Cursors.Hand;
            _btnInstallService.Click += BtnInstallService_Click;
            Controls.Add(_btnInstallService);

            _pollTimer = new System.Windows.Forms.Timer();
            _pollTimer.Interval = 1500;
            _pollTimer.Tick += delegate { RefreshStatus(); };

            _debounceTimer = new System.Windows.Forms.Timer();
            _debounceTimer.Interval = 65;
            _debounceTimer.Tick += DebounceTimer_Tick;

            _animTimer = new System.Windows.Forms.Timer();
            _animTimer.Interval = 16;
            _animTimer.Tick += AnimTimer_Tick;

            Deactivate += delegate
            {
                if (_editorForm == null || !_editorForm.Visible)
                {
                    HideAnimated();
                }
            };
            Paint += FanPopupForm_Paint;
        }

        private void AnimTimer_Tick(object sender, EventArgs e)
        {
            long nowMs = _animClock.ElapsedMilliseconds;
            float dt = (nowMs - _lastAnimMs) / 1000f;
            _lastAnimMs = nowMs;
            if (dt <= 0f) dt = 0.016f;
            if (dt > 0.05f) dt = 0.05f;

            // 1. Open / Close slide + fade animation
            if (_isOpening)
            {
                _openProgress += dt / 0.16f;
                if (_openProgress >= 1f)
                {
                    _openProgress = 1f;
                    _isOpening = false;
                }
                float ease = AnimMath.EaseOutCubic(_openProgress);
                Opacity = ease;
                int offsetY = (int)Math.Round((1f - ease) * S(12) * _slideDirection);
                Location = new Point(_targetLocation.X, _targetLocation.Y + offsetY);
            }
            else if (_isClosing)
            {
                _openProgress -= dt / 0.11f;
                if (_openProgress <= 0f)
                {
                    _openProgress = 0f;
                    _isClosing = false;
                    Opacity = 0.0;
                    _animTimer.Stop();
                    _animClock.Stop();
                    Hide();
                    return;
                }
                float ease = AnimMath.EaseOutCubic(_openProgress);
                Opacity = ease;
                int offsetY = (int)Math.Round((1f - ease) * S(10) * _slideDirection);
                Location = new Point(_targetLocation.X, _targetLocation.Y + offsetY);
            }

            // 2. Dynamic fan rotation with inertia
            int rpmVal = 0;
            int.TryParse(_fanRpm, out rpmVal);
            float targetAngular = 0f;
            if (_serviceConnected)
            {
                if (rpmVal > 0)
                {
                    targetAngular = Math.Min(760f, 110f + (rpmVal / 5000f) * 600f);
                }
                else if (_mode == FanMode.Manual && _manualPercent > 0)
                {
                    targetAngular = 90f + _manualPercent * 5.4f;
                }
                else if (_mode == FanMode.Curve && _appliedPercent > 0)
                {
                    targetAngular = 90f + _appliedPercent * 5.4f;
                }
            }
            _fanAngularSpeed = AnimMath.Damp(_fanAngularSpeed, targetAngular, 5.5f, dt);
            if (_fanAngularSpeed < 0.5f && targetAngular == 0f) _fanAngularSpeed = 0f;
            _fanAngle = (_fanAngle + _fanAngularSpeed * dt) % 360f;

            // 3. Pulse phase for live indicators
            _pulsePhase = (_pulsePhase + dt * 3.4f) % (float)(Math.PI * 2.0);

            // 4. Smooth color transitions
            float colorT = 1f - (float)Math.Exp(-12f * dt);
            Color targetAccent = _mode == FanMode.Curve ? AccentGreen : AccentBlue;
            Color targetFanCol = _mode == FanMode.Manual
                ? AccentBlue
                : (_mode == FanMode.Curve ? AccentGreen : Color.FromArgb(195, 200, 210));
            Color targetPillText = !_serviceConnected
                ? AccentRed
                : (_mode == FanMode.Manual ? AccentBlue : (_mode == FanMode.Curve ? AccentGreen : TextMuted));
            Color targetPillBg = !_serviceConnected
                ? Color.FromArgb(54, 24, 28)
                : (_mode == FanMode.Manual
                    ? Color.FromArgb(20, 50, 68)
                    : (_mode == FanMode.Curve ? Color.FromArgb(18, 52, 42) : Color.FromArgb(34, 35, 40)));

            _curAccent = AnimMath.LerpColor(_curAccent, targetAccent, colorT);
            _curFanColor = AnimMath.LerpColor(_curFanColor, targetFanCol, colorT);
            _curPillText = AnimMath.LerpColor(_curPillText, targetPillText, colorT);
            _curPillBg = AnimMath.LerpColor(_curPillBg, targetPillBg, colorT);

            // 5. Smooth percentage readout
            float targetPct = _mode == FanMode.Curve ? (float)_appliedPercent : (float)_manualPercent;
            if (_slider.IsDragging)
            {
                _displayPercent = targetPct;
            }
            else
            {
                _displayPercent = AnimMath.Damp(_displayPercent, targetPct, 14f, dt);
                if (Math.Abs(_displayPercent - targetPct) < 0.15f) _displayPercent = targetPct;
            }

            // 6. Sync mini curve preview animation
            if (_curvePreview.Visible)
            {
                _curvePreview.StepAnimation(dt, _pulsePhase);
            }

            Invalidate();
        }

        private CurveProfile ActiveProfile()
        {
            if (_profiles == null || _profiles.Count == 0)
                _profiles = Program.DefaultProfiles(null);
            if (_activeProfileIndex < 0 || _activeProfileIndex >= _profiles.Count)
                _activeProfileIndex = 0;
            return _profiles[_activeProfileIndex];
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try
            {
                int pref = DWMWCP_ROUND;
                DwmSetWindowAttribute(Handle, DWMWA_WINDOW_CORNER_PREFERENCE, ref pref, sizeof(int));
            }
            catch { }
        }

        private void FanPopupForm_Paint(object sender, PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;

            using (Pen borderPen = new Pen(BorderDark, 1f))
            {
                g.DrawRectangle(borderPen, 0, 0, Width - 1, Height - 1);
            }

            using (Font titleFont = new Font("Segoe UI Semibold", 11.5f, FontStyle.Bold))
            using (SolidBrush whiteBrush = new SolidBrush(TextPrimary))
            using (SolidBrush accentBrush = new SolidBrush(_curAccent))
            {
                string brand = "ZenCool";
                SizeF brandSize = g.MeasureString(brand, titleFont, PointF.Empty, StringFormat.GenericTypographic);
                g.DrawString(brand, titleFont, whiteBrush, S(18), S(14), StringFormat.GenericTypographic);
                g.DrawString(".", titleFont, accentBrush, S(18) + brandSize.Width, S(14), StringFormat.GenericTypographic);
            }

            string pillText = !_serviceConnected
                ? "OFFLINE"
                : (_mode == FanMode.Manual ? "MANUAL" : (_mode == FanMode.Curve ? "CURVA" : "AUTO"));

            bool showPulseDot = !_serviceConnected || _mode == FanMode.Manual || _mode == FanMode.Curve;
            Rectangle pillRect = new Rectangle(S(256), S(15), S(76), S(22));
            using (GraphicsPath pillPath = RoundedRectPath(pillRect, S(11)))
            using (SolidBrush pillBrush = new SolidBrush(_curPillBg))
            using (Font pillFont = new Font("Segoe UI Semibold", 7.5f, FontStyle.Bold))
            using (SolidBrush pillTextBrush = new SolidBrush(_curPillText))
            using (StringFormat sf = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
            {
                g.FillPath(pillBrush, pillPath);
                if (showPulseDot)
                {
                    float pulse = 0.5f + 0.5f * (float)Math.Sin(_pulsePhase);
                    float dotCx = pillRect.X + Sf(11f);
                    float dotCy = pillRect.Y + pillRect.Height / 2f;
                    float haloR = Sf(3.2f) + pulse * Sf(2.4f);
                    int haloAlpha = (int)Math.Round(110f * (1f - pulse * 0.65f));
                    using (SolidBrush haloBrush = new SolidBrush(Color.FromArgb(haloAlpha, _curPillText)))
                    {
                        g.FillEllipse(haloBrush, dotCx - haloR, dotCy - haloR, haloR * 2f, haloR * 2f);
                    }
                    float dotR = Sf(2.4f);
                    g.FillEllipse(pillTextBrush, dotCx - dotR, dotCy - dotR, dotR * 2f, dotR * 2f);

                    Rectangle textRect = new Rectangle(pillRect.X + S(12), pillRect.Y, pillRect.Width - S(14), pillRect.Height);
                    g.DrawString(pillText, pillFont, pillTextBrush, textRect, sf);
                }
                else
                {
                    g.DrawString(pillText, pillFont, pillTextBrush, pillRect, sf);
                }
            }

            Rectangle cardRect = new Rectangle(S(16), S(94), S(318), S(118));
            using (GraphicsPath cardPath = RoundedRectPath(cardRect, S(10)))
            using (SolidBrush cardBrush = new SolidBrush(CardBg))
            using (Pen cardPen = new Pen(CardBorder, 1f))
            {
                g.FillPath(cardBrush, cardPath);
                g.DrawPath(cardPen, cardPath);
            }

            // Subtle animated accent highlight along the top edge of the card
            if (_serviceConnected && _mode != FanMode.Auto)
            {
                float pulse = 0.5f + 0.5f * (float)Math.Sin(_pulsePhase);
                int glowAlpha = (int)Math.Round(45f + pulse * 35f);
                using (LinearGradientBrush topGlow = new LinearGradientBrush(
                    new Rectangle(cardRect.X + S(12), cardRect.Y, cardRect.Width - S(24), Math.Max(2, S(2))),
                    Color.FromArgb(0, _curAccent),
                    Color.FromArgb(glowAlpha, _curAccent),
                    0f))
                {
                    ColorBlend cb = new ColorBlend(3);
                    cb.Positions = new float[] { 0f, 0.5f, 1f };
                    cb.Colors = new Color[]
                    {
                        Color.FromArgb(0, _curAccent),
                        Color.FromArgb(glowAlpha, _curAccent),
                        Color.FromArgb(0, _curAccent)
                    };
                    topGlow.InterpolationColors = cb;
                    using (Pen glowPen = new Pen(topGlow, Math.Max(1.2f, Sf(1.5f))))
                    {
                        g.DrawLine(glowPen, cardRect.X + S(16), cardRect.Y + 1, cardRect.Right - S(16), cardRect.Y + 1);
                    }
                }
            }

            Rectangle iconBox = new Rectangle(S(30), S(108), S(38), S(38));
            using (GraphicsPath iconBoxPath = RoundedRectPath(iconBox, S(8)))
            using (SolidBrush iconBoxBrush = new SolidBrush(IconBoxBg))
            {
                g.FillPath(iconBoxBrush, iconBoxPath);
                if (_serviceConnected && _fanAngularSpeed > 5f)
                {
                    float speedNorm = AnimMath.Clamp01(_fanAngularSpeed / 650f);
                    int ringAlpha = (int)Math.Round(35f + speedNorm * 65f);
                    using (Pen iconGlowPen = new Pen(Color.FromArgb(ringAlpha, _curFanColor), 1f))
                    {
                        g.DrawPath(iconGlowPen, iconBoxPath);
                    }
                }
            }
            DrawMiniFan(g, iconBox.X + iconBox.Width / 2f, iconBox.Y + iconBox.Height / 2f, Sf(10f), _curFanColor, _fanAngle);

            CurveProfile activeProf = ActiveProfile();
            string cardTitle = _mode == FanMode.Manual
                ? "Control 100% Manual"
                : (_mode == FanMode.Curve ? activeProf.Name : "Control Automático");
            string sub = _serviceConnected
                ? string.Format("{0} °C  •  {1} RPM", _cpuTemp, _fanRpm)
                : "Servicio sin instalar";

            using (Font cardTitleFont = new Font("Segoe UI", 9.5f, FontStyle.Regular))
            using (Font cardSubFont = new Font("Segoe UI", 8.5f, FontStyle.Regular))
            using (SolidBrush whiteBrush = new SolidBrush(TextPrimary))
            using (SolidBrush mutedBrush = new SolidBrush(TextMuted))
            {
                g.DrawString(cardTitle, cardTitleFont, whiteBrush, S(80), S(107));
                g.DrawString(sub, cardSubFont, mutedBrush, S(80), S(127));
            }

            if (_mode == FanMode.Auto)
            {
                using (Font biosFont = new Font("Segoe UI Semibold", 10.5f, FontStyle.Bold))
                using (SolidBrush mutedBrush = new SolidBrush(TextMuted))
                {
                    StringFormat rf = new StringFormat { Alignment = StringAlignment.Far };
                    g.DrawString("BIOS", biosFont, mutedBrush, S(320), S(115), rf);
                }
            }
            else
            {
                int displayPct = Math.Max(0, Math.Min(100, (int)Math.Round(_displayPercent)));
                string pctNum = displayPct.ToString();
                using (Font numFont = new Font("Segoe UI Semibold", 14f, FontStyle.Bold))
                using (Font symFont = new Font("Segoe UI", 9.5f, FontStyle.Regular))
                using (SolidBrush numBrush = new SolidBrush(TextPrimary))
                using (SolidBrush symBrush = new SolidBrush(TextMuted))
                {
                    SizeF numSize = g.MeasureString(pctNum, numFont);
                    SizeF symSize = g.MeasureString("%", symFont);
                    float totalW = numSize.Width + symSize.Width - Sf(6f);
                    float startX = S(322) - totalW;
                    g.DrawString(pctNum, numFont, numBrush, startX, S(111));
                    g.DrawString("%", symFont, symBrush, startX + numSize.Width - Sf(5f), S(116));
                }
            }

            using (Pen divPen = new Pen(DividerColor, 1f))
            {
                g.DrawLine(divPen, 0, S(226), Width, S(226));
            }

            string footerText;
            if (!_serviceConnected)
            {
                footerText = "Servicio inactivo";
            }
            else if (_mode == FanMode.Manual)
            {
                footerText = _manualPercent == 0
                    ? "Ventilador detenido manualmente (0%)"
                    : string.Format("Manual fijo al {0}%", _manualPercent);
            }
            else if (_mode == FanMode.Curve)
            {
                footerText = string.Format("Curva \"{0}\" • {1}% a {2} °C", activeProf.Name, _appliedPercent, _cpuTemp);
            }
            else
            {
                footerText = "Modo automático (Windows / BIOS)";
            }

            using (Font footFont = new Font("Segoe UI", 8.2f, FontStyle.Regular))
            using (SolidBrush footBrush = new SolidBrush(_serviceConnected ? TextMuted : AccentRed))
            {
                g.DrawString(footerText, footFont, footBrush, S(18), S(241));
            }
        }

        private void BtnSwitchProfile_Click(object sender, EventArgs e)
        {
            if (_profiles == null || _profiles.Count <= 1)
            {
                OpenCurveEditor();
                return;
            }
            int next = (_activeProfileIndex + 1) % _profiles.Count;
            _activeProfileIndex = next;
            _mode = FanMode.Curve;
            _modeBar.SetModeSilently(FanMode.Curve);
            _appliedPercent = Program.EvaluateCurve(ActiveProfile().Points, (int)_cpuTemp);
            SendCommandAsync("SET_PROFILE " + next);
            UpdateUi();
        }

        private static void DrawMiniFan(Graphics g, float cx, float cy, float radius, Color color, float angleDeg)
        {
            using (SolidBrush brush = new SolidBrush(color))
            {
                for (int i = 0; i < 3; i++)
                {
                    GraphicsState st = g.Save();
                    g.TranslateTransform(cx, cy);
                    g.RotateTransform(angleDeg + i * 120f);
                    using (GraphicsPath p = new GraphicsPath())
                    {
                        float r = radius;
                        p.AddBezier(0, -r * 0.15f, r * 0.55f, -r * 0.35f, r * 0.8f, -r * 0.9f, r * 0.15f, -r);
                        p.AddBezier(r * 0.15f, -r, -r * 0.2f, -r, -r * 0.28f, -r * 0.45f, 0, -r * 0.15f);
                        g.FillPath(brush, p);
                    }
                    g.Restore(st);
                }
                g.FillEllipse(brush, cx - radius * 0.2f, cy - radius * 0.2f, radius * 0.4f, radius * 0.4f);
            }
        }

        private static GraphicsPath RoundedRectPath(Rectangle bounds, int radius)
        {
            int d = radius * 2;
            GraphicsPath path = new GraphicsPath();
            path.AddArc(bounds.X, bounds.Y, d, d, 180, 90);
            path.AddArc(bounds.Right - d, bounds.Y, d, d, 270, 90);
            path.AddArc(bounds.Right - d, bounds.Bottom - d, d, d, 0, 90);
            path.AddArc(bounds.X, bounds.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        public void ShowNearTray()
        {
            RefreshStatus();

            Screen scr = Screen.FromPoint(Cursor.Position);
            Rectangle wa = scr.WorkingArea;
            Rectangle bounds = scr.Bounds;
            Point cur = Cursor.Position;

            int bottomLimit = wa.Bottom;
            int topLimit = wa.Top;

            try
            {
                IntPtr taskbar = FindWindow("Shell_TrayWnd", null);
                RECT tbRect;
                if (taskbar != IntPtr.Zero && GetWindowRect(taskbar, out tbRect))
                {
                    Rectangle tb = Rectangle.FromLTRB(tbRect.Left, tbRect.Top, tbRect.Right, tbRect.Bottom);
                    if (tb.IntersectsWith(bounds))
                    {
                        if (tb.Top >= bounds.Top + bounds.Height / 2)
                        {
                            bottomLimit = Math.Min(bottomLimit, tb.Top);
                        }
                        else if (tb.Bottom <= bounds.Top + bounds.Height / 2)
                        {
                            topLimit = Math.Max(topLimit, tb.Bottom);
                        }
                    }
                }
            }
            catch { }

            int x = cur.X - Width / 2;
            if (x + Width > wa.Right - S(10)) x = wa.Right - Width - S(10);
            if (x < wa.Left + S(10)) x = wa.Left + S(10);

            int y = bottomLimit - Height - S(12);
            _slideDirection = 1;
            if (cur.Y < bounds.Top + 100)
            {
                y = topLimit + S(12);
                _slideDirection = -1;
            }

            _targetLocation = new Point(x, y);
            _isClosing = false;
            _isOpening = true;
            if (!Visible)
            {
                _openProgress = 0f;
                Opacity = 0.0;
                Location = new Point(x, y + S(12) * _slideDirection);
                Show();
            }
            Activate();
            _pollTimer.Start();

            if (!_animClock.IsRunning)
            {
                _animClock.Restart();
                _lastAnimMs = 0;
            }
            _animTimer.Start();
        }

        public void HideAnimated()
        {
            if (!Visible || _isClosing) return;
            _isOpening = false;
            _isClosing = true;
            if (!_animClock.IsRunning)
            {
                _animClock.Restart();
                _lastAnimMs = 0;
            }
            _animTimer.Start();
        }

        protected override void OnVisibleChanged(EventArgs e)
        {
            base.OnVisibleChanged(e);
            if (!Visible)
            {
                _pollTimer.Stop();
                _animTimer.Stop();
                _animClock.Stop();
                _isOpening = false;
                _isClosing = false;
            }
        }

        public void SetMode(FanMode mode)
        {
            _mode = mode;
            _modeBar.SetModeSilently(mode);
            if (mode == FanMode.Auto)
            {
                SendCommandAsync("MODE AUTO");
            }
            else if (mode == FanMode.Manual)
            {
                SendCommandAsync("MODE MANUAL " + _manualPercent);
            }
            else
            {
                _appliedPercent = Program.EvaluateCurve(ActiveProfile().Points, (int)_cpuTemp);
                SendCommandAsync("MODE CURVE");
            }
            UpdateUi();
        }

        public void OpenCurveEditor()
        {
            if (_editorForm != null && !_editorForm.IsDisposed)
            {
                _editorForm.UpdateLive((int)_cpuTemp, _profiles, _activeProfileIndex);
                _editorForm.BringToFront();
                _editorForm.Activate();
                return;
            }

            _editorForm = new CurveEditorForm(_scale, _profiles, _activeProfileIndex, (int)_cpuTemp, OnProfilesSaved);
            _editorForm.FormClosed += delegate { _editorForm = null; };
            _editorForm.Show();
            _editorForm.Activate();
        }

        private void OnProfilesSaved(List<CurveProfile> newProfiles, int activeIdx)
        {
            _profiles = newProfiles;
            _activeProfileIndex = Math.Max(0, Math.Min(_profiles.Count - 1, activeIdx));
            _mode = FanMode.Curve;
            _modeBar.SetModeSilently(FanMode.Curve);
            _appliedPercent = Program.EvaluateCurve(ActiveProfile().Points, (int)_cpuTemp);

            string payload = _activeProfileIndex + "|" + Program.SerializeProfiles(_profiles);
            SendCommandAsync("SAVE_PROFILES " + payload);
            UpdateUi();
        }

        private void ModeBar_ModeChanged(object sender, EventArgs e)
        {
            SetMode(_modeBar.SelectedMode);
        }

        private void Slider_ValueChanged(object sender, EventArgs e)
        {
            _manualPercent = _slider.Value;
            _mode = FanMode.Manual;
            _modeBar.SetModeSilently(FanMode.Manual);

            _pendingManualSpeed = _manualPercent;
            _debounceTimer.Stop();
            _debounceTimer.Start();
            UpdateUi();
        }

        private void DebounceTimer_Tick(object sender, EventArgs e)
        {
            _debounceTimer.Stop();
            if (_pendingManualSpeed >= 0)
            {
                int val = _pendingManualSpeed;
                _pendingManualSpeed = -1;
                SendCommandAsync("MODE MANUAL " + val);
            }
        }

        private void SendCommandAsync(string cmd)
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                try
                {
                    Program.SendPipeCommand(cmd, 800);
                }
                catch { }
            });
        }

        private void RefreshStatus()
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                bool connected = false;
                ulong temp = 0;
                string rpm = "0";
                FanMode mode = _mode;
                int manualPct = _manualPercent;
                int appliedPct = _appliedPercent;
                int activeIdx = _activeProfileIndex;
                List<CurveProfile> profiles = _profiles;

                try
                {
                    string resp = Program.SendPipeCommand("STATUS", 400);
                    if (resp.StartsWith("OK|"))
                    {
                        string[] parts = resp.Split('|');
                        if (parts.Length >= 8)
                        {
                            connected = true;
                            ulong.TryParse(parts[1], out temp);
                            rpm = parts[2];
                            int m;
                            if (int.TryParse(parts[3], out m) && m >= 0 && m <= 2) mode = (FanMode)m;
                            int.TryParse(parts[4], out manualPct);
                            int.TryParse(parts[5], out appliedPct);
                            int.TryParse(parts[6], out activeIdx);
                            profiles = Program.ParseProfiles(parts[7]);
                        }
                    }
                }
                catch
                {
                    connected = false;
                }

                try
                {
                    if (!IsDisposed && IsHandleCreated)
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            _serviceConnected = connected;
                            _cpuTemp = temp;
                            _fanRpm = rpm;

                            if (!_slider.IsDragging && _pendingManualSpeed < 0)
                            {
                                _mode = mode;
                                _manualPercent = manualPct;
                                _appliedPercent = appliedPct;
                                _profiles = profiles;
                                _activeProfileIndex = Math.Max(0, Math.Min(_profiles.Count - 1, activeIdx));
                                _modeBar.SetModeSilently(_mode);
                                _slider.SetValueSilently(_manualPercent);
                            }

                            if (_editorForm != null && !_editorForm.IsDisposed)
                            {
                                _editorForm.UpdateLiveTemp((int)_cpuTemp);
                            }

                            UpdateUi();
                        });
                    }
                }
                catch { }
            });
        }

        private void UpdateUi()
        {
            _btnInstallService.Visible = !_serviceConnected;

            bool isCurve = _mode == FanMode.Curve;
            _slider.Visible = !isCurve;
            _curvePreview.Visible = isCurve;
            _btnSwitchProfile.Visible = isCurve;
            _btnEditCurve.Visible = isCurve;

            _slider.AccentActive = (_mode == FanMode.Manual);
            _slider.Invalidate();

            CurveProfile prof = ActiveProfile();
            if (isCurve)
            {
                string shortName = prof.Name.Length > 10 ? prof.Name.Substring(0, 9) + "…" : prof.Name;
                _btnSwitchProfile.Text = shortName + " ↻";
                _curvePreview.SetData(prof.Points, (int)_cpuTemp);
            }

            Invalidate();

            if (_onStateChanged != null)
            {
                int pct = isCurve ? _appliedPercent : _manualPercent;
                _onStateChanged(_mode, pct, prof.Name);
            }
        }

        private void BtnInstallService_Click(object sender, EventArgs e)
        {
            string exeDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            string installBat = Path.Combine(exeDir, "install.bat");
            if (File.Exists(installBat))
            {
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo(installBat);
                    psi.WorkingDirectory = exeDir;
                    Process.Start(psi);
                }
                catch { }
            }
        }
    }

    // =========================================================================
    // 3-Way Segmented Mode Control (Auto | Manual | Curva) with Sliding Pill
    // =========================================================================
    class SegmentedModeBar : Control
    {
        private FanMode _mode = FanMode.Auto;
        private readonly float _scale;
        private readonly System.Windows.Forms.Timer _animTimer;
        private readonly Stopwatch _clock = new Stopwatch();
        private long _lastMs = 0;

        private float _pillPos = 0f;
        private Color _pillBg = Color.FromArgb(44, 46, 54);
        private int _hoverIndex = -1;
        private float[] _hoverAlpha = new float[3];

        public event EventHandler ModeChanged;

        public FanMode SelectedMode
        {
            get { return _mode; }
            set
            {
                if (_mode != value)
                {
                    _mode = value;
                    StartAnim();
                    if (ModeChanged != null) ModeChanged(this, EventArgs.Empty);
                }
            }
        }

        public void SetModeSilently(FanMode mode)
        {
            if (_mode != mode)
            {
                _mode = mode;
                StartAnim();
            }
        }

        public SegmentedModeBar(float scale)
        {
            _scale = scale;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint, true);
            BackColor = Color.FromArgb(18, 18, 20);
            Cursor = Cursors.Hand;

            _animTimer = new System.Windows.Forms.Timer();
            _animTimer.Interval = 16;
            _animTimer.Tick += AnimTimer_Tick;
        }

        private void StartAnim()
        {
            if (!_clock.IsRunning)
            {
                _clock.Restart();
                _lastMs = 0;
            }
            if (!_animTimer.Enabled) _animTimer.Start();
            Invalidate();
        }

        private Color TargetPillBg()
        {
            if (_mode == FanMode.Manual) return Color.FromArgb(24, 52, 70);
            if (_mode == FanMode.Curve) return Color.FromArgb(20, 54, 44);
            return Color.FromArgb(44, 46, 54);
        }

        private void AnimTimer_Tick(object sender, EventArgs e)
        {
            long now = _clock.ElapsedMilliseconds;
            float dt = (now - _lastMs) / 1000f;
            _lastMs = now;
            if (dt <= 0f) dt = 0.016f;
            if (dt > 0.05f) dt = 0.05f;

            float targetPos = (float)_mode;
            _pillPos = AnimMath.Damp(_pillPos, targetPos, 18f, dt);

            float colorT = 1f - (float)Math.Exp(-14f * dt);
            Color tgtBg = TargetPillBg();
            _pillBg = AnimMath.LerpColor(_pillBg, tgtBg, colorT);

            bool settled = Math.Abs(_pillPos - targetPos) < 0.004f
                && Math.Abs(_pillBg.R - tgtBg.R) <= 1
                && Math.Abs(_pillBg.G - tgtBg.G) <= 1
                && Math.Abs(_pillBg.B - tgtBg.B) <= 1;

            for (int i = 0; i < 3; i++)
            {
                float tgtHover = (i == _hoverIndex && i != (int)_mode) ? 1f : 0f;
                _hoverAlpha[i] = AnimMath.Damp(_hoverAlpha[i], tgtHover, 16f, dt);
                if (Math.Abs(_hoverAlpha[i] - tgtHover) > 0.01f) settled = false;
                else _hoverAlpha[i] = tgtHover;
            }

            if (settled)
            {
                _pillPos = targetPos;
                _pillBg = tgtBg;
                _animTimer.Stop();
                _clock.Stop();
            }

            Invalidate();
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            int segW = Math.Max(1, Width / 3);
            int idx = Math.Max(0, Math.Min(2, e.X / segW));
            if (idx != _hoverIndex)
            {
                _hoverIndex = idx;
                StartAnim();
            }
            base.OnMouseMove(e);
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            if (_hoverIndex != -1)
            {
                _hoverIndex = -1;
                StartAnim();
            }
            base.OnMouseLeave(e);
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
            {
                int segW = Width / 3;
                int idx = Math.Max(0, Math.Min(2, e.X / Math.Max(1, segW)));
                SelectedMode = (FanMode)idx;
            }
            base.OnMouseDown(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;

            int radius = (int)Math.Round(9 * _scale);
            using (GraphicsPath bgPath = RoundedRect(new Rectangle(0, 0, Width - 1, Height - 1), radius))
            using (SolidBrush bgBrush = new SolidBrush(Color.FromArgb(26, 26, 30)))
            using (Pen borderPen = new Pen(Color.FromArgb(42, 42, 48), 1f))
            {
                g.FillPath(bgBrush, bgPath);
                g.DrawPath(borderPen, bgPath);
            }

            int pad = (int)Math.Round(3 * _scale);
            float segW = (Width - pad * 2f) / 3f;

            // Subtle hover highlight for non-selected segments
            for (int i = 0; i < 3; i++)
            {
                if (_hoverAlpha[i] > 0.01f)
                {
                    Rectangle hr = new Rectangle((int)Math.Round(pad + i * segW), pad, (int)Math.Round(segW), Height - pad * 2 - 1);
                    int a = (int)Math.Round(_hoverAlpha[i] * 26f);
                    using (GraphicsPath hp = RoundedRect(hr, Math.Max(4, radius - 2)))
                    using (SolidBrush hb = new SolidBrush(Color.FromArgb(a, 255, 255, 255)))
                    {
                        g.FillPath(hb, hp);
                    }
                }
            }

            int selX = (int)Math.Round(pad + _pillPos * segW);
            Rectangle selRect = new Rectangle(selX, pad, (int)Math.Round(segW), Height - pad * 2 - 1);
            using (GraphicsPath selPath = RoundedRect(selRect, Math.Max(4, radius - 2)))
            using (SolidBrush selBrush = new SolidBrush(_pillBg))
            {
                g.FillPath(selBrush, selPath);
            }

            string[] labels = new string[] { "Auto", "Manual", "Curva" };
            Color mutedText = Color.FromArgb(145, 148, 158);
            Color[] activeCols = new Color[]
            {
                Color.White,
                Color.FromArgb(56, 189, 248),
                Color.FromArgb(52, 211, 153)
            };

            using (Font f = new Font("Segoe UI Semibold", 8.5f, FontStyle.Bold))
            using (StringFormat sf = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
            {
                for (int i = 0; i < 3; i++)
                {
                    Rectangle r = new Rectangle((int)Math.Round(pad + i * segW), 0, (int)Math.Round(segW), Height);
                    float proximity = AnimMath.Clamp01(1f - Math.Abs(_pillPos - i));
                    Color textCol = AnimMath.LerpColor(mutedText, activeCols[i], proximity);
                    if (_hoverAlpha[i] > 0.01f && proximity < 0.5f)
                    {
                        textCol = AnimMath.LerpColor(textCol, Color.FromArgb(210, 214, 224), _hoverAlpha[i] * 0.6f);
                    }
                    using (SolidBrush tb = new SolidBrush(textCol))
                    {
                        g.DrawString(labels[i], f, tb, r, sf);
                    }
                }
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                _animTimer.Stop();
                _animTimer.Dispose();
            }
            base.Dispose(disposing);
        }

        private static GraphicsPath RoundedRect(Rectangle b, int r)
        {
            int d = r * 2;
            GraphicsPath p = new GraphicsPath();
            p.AddArc(b.X, b.Y, d, d, 180, 90);
            p.AddArc(b.Right - d, b.Y, d, d, 270, 90);
            p.AddArc(b.Right - d, b.Bottom - d, d, d, 0, 90);
            p.AddArc(b.X, b.Bottom - d, d, d, 90, 90);
            p.CloseFigure();
            return p;
        }
    }

    // =========================================================================
    // Mini Curve Preview inside the Popup Card
    // =========================================================================
    class MiniCurvePreview : Control
    {
        private readonly float _scale;
        private List<CurvePoint> _curve = Program.DefaultCurve();
        private int _cpuTemp = 50;
        private float _displayTemp = 50f;
        private float _pulsePhase = 0f;
        private bool _isHovered = false;
        private float _hoverBlend = 0f;

        public MiniCurvePreview(float scale)
        {
            _scale = scale;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint, true);
            BackColor = Color.FromArgb(28, 28, 32);
            Cursor = Cursors.Hand;
        }

        public void SetData(List<CurvePoint> curve, int cpuTemp)
        {
            _curve = curve ?? Program.DefaultCurve();
            _cpuTemp = cpuTemp;
            if (_displayTemp <= 0f) _displayTemp = cpuTemp;
            Invalidate();
        }

        public void StepAnimation(float dt, float pulsePhase)
        {
            _pulsePhase = pulsePhase;
            _displayTemp = AnimMath.Damp(_displayTemp, (float)_cpuTemp, 8f, dt);
            _hoverBlend = AnimMath.Damp(_hoverBlend, _isHovered ? 1f : 0f, 14f, dt);
            Invalidate();
        }

        protected override void OnMouseEnter(EventArgs e)
        {
            _isHovered = true;
            base.OnMouseEnter(e);
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            _isHovered = false;
            base.OnMouseLeave(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;

            Rectangle box = new Rectangle(0, 0, Width - 1, Height - 1);
            Color borderCol = AnimMath.LerpColor(Color.FromArgb(44, 46, 54), Color.FromArgb(52, 140, 108), _hoverBlend);
            using (SolidBrush bg = new SolidBrush(Color.FromArgb(22, 22, 26)))
            using (Pen border = new Pen(borderCol, 1f))
            {
                g.FillRectangle(bg, box);
                g.DrawRectangle(border, box);
            }

            if (_curve.Count < 2) return;

            int pad = (int)Math.Round(5 * _scale);
            int w = Math.Max(1, Width - pad * 2);
            int h = Math.Max(1, Height - pad * 2);

            PointF[] pts = new PointF[_curve.Count + 2];
            pts[0] = new PointF(pad, pad + h - (_curve[0].Percent / 100f) * h);
            for (int i = 0; i < _curve.Count; i++)
            {
                float x = pad + ((_curve[i].Temp - 30f) / 70f) * w;
                float y = pad + h - (_curve[i].Percent / 100f) * h;
                pts[i + 1] = new PointF(x, y);
            }
            pts[_curve.Count + 1] = new PointF(pad + w, pad + h - (_curve[_curve.Count - 1].Percent / 100f) * h);

            PointF[] poly = new PointF[pts.Length + 2];
            pts.CopyTo(poly, 0);
            poly[poly.Length - 2] = new PointF(pad + w, pad + h);
            poly[poly.Length - 1] = new PointF(pad, pad + h);

            using (LinearGradientBrush areaGrad = new LinearGradientBrush(
                new Rectangle(pad, pad, w, Math.Max(2, h)),
                Color.FromArgb(65, 52, 211, 153),
                Color.FromArgb(6, 52, 211, 153),
                90f))
            {
                g.FillPolygon(areaGrad, poly);
            }

            using (Pen linePen = new Pen(Color.FromArgb(52, 211, 153), Math.Max(1.5f, 1.8f * _scale)))
            {
                g.DrawLines(linePen, pts);
            }

            float clampedT = Math.Max(30f, Math.Min(100f, _displayTemp));
            int pct = Program.EvaluateCurve(_curve, (int)Math.Round(_displayTemp));
            float dx = pad + ((clampedT - 30f) / 70f) * w;
            float dy = pad + h - (pct / 100f) * h;

            float pulse = 0.5f + 0.5f * (float)Math.Sin(_pulsePhase);
            float haloR = (3.5f + pulse * 3.2f) * _scale;
            int haloAlpha = (int)Math.Round(120f * (1f - pulse * 0.7f));
            using (SolidBrush haloBrush = new SolidBrush(Color.FromArgb(haloAlpha, 52, 211, 153)))
            {
                g.FillEllipse(haloBrush, dx - haloR, dy - haloR, haloR * 2f, haloR * 2f);
            }

            float r = 2.8f * _scale;
            using (SolidBrush dotBrush = new SolidBrush(Color.White))
            {
                g.FillEllipse(dotBrush, dx - r, dy - r, r * 2, r * 2);
            }
        }
    }

    // =========================================================================
    // Interactive Curve Editor Window with Multi-Profile Support
    // =========================================================================
    class CurveEditorForm : Form
    {
        private readonly float _scale;
        private readonly List<CurveProfile> _profiles;
        private int _selectedIndex;
        private readonly Action<List<CurveProfile>, int> _onSave;
        private int _cpuTemp;
        private float _displayTemp;
        private int _dragIndex = -1;
        private int _hoverIndex = -1;
        private bool _draggingWindow = false;
        private Point _dragOffset;
        private bool _updatingCombo = false;

        private readonly System.Windows.Forms.Timer _animTimer;
        private readonly Stopwatch _animClock = new Stopwatch();
        private long _lastAnimMs = 0;
        private float _fadeProgress = 0f;
        private float _pulsePhase = 0f;
        private readonly float[] _nodeFocus = new float[16];

        private readonly ComboBox _cmbProfiles;
        private readonly Button _btnNew;
        private readonly Button _btnDelete;

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);
        private const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
        private const int DWMWCP_ROUND = 2;

        private int S(int px) { return (int)Math.Round(px * _scale); }
        private float Sf(float px) { return px * _scale; }

        public CurveEditorForm(float scale, List<CurveProfile> profiles, int activeIdx, int cpuTemp, Action<List<CurveProfile>, int> onSave)
        {
            _scale = scale;
            _profiles = new List<CurveProfile>();
            for (int i = 0; i < profiles.Count; i++)
                _profiles.Add(profiles[i].Clone());
            if (_profiles.Count == 0)
                _profiles = Program.DefaultProfiles(null);

            _selectedIndex = Math.Max(0, Math.Min(_profiles.Count - 1, activeIdx));
            _cpuTemp = cpuTemp;
            _displayTemp = cpuTemp;
            _onSave = onSave;

            Text = "Editor de Curvas — ZenCool";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(18, 18, 20);
            ForeColor = Color.FromArgb(242, 244, 248);
            DoubleBuffered = true;
            Opacity = 0.0;
            ClientSize = new Size(S(520), S(424));

            _animTimer = new System.Windows.Forms.Timer();
            _animTimer.Interval = 16;
            _animTimer.Tick += AnimTimer_Tick;

            Button btnClose = new Button();
            btnClose.Text = "✕";
            btnClose.FlatStyle = FlatStyle.Flat;
            btnClose.FlatAppearance.BorderSize = 0;
            btnClose.FlatAppearance.MouseOverBackColor = Color.FromArgb(44, 46, 54);
            btnClose.BackColor = Color.FromArgb(18, 18, 20);
            btnClose.ForeColor = Color.FromArgb(150, 154, 166);
            btnClose.Font = new Font("Segoe UI", 9.5f);
            btnClose.Location = new Point(S(476), S(10));
            btnClose.Size = new Size(S(32), S(28));
            btnClose.Cursor = Cursors.Hand;
            btnClose.Click += delegate { Close(); };
            Controls.Add(btnClose);

            // Profile selector bar
            _cmbProfiles = new ComboBox();
            _cmbProfiles.DropDownStyle = ComboBoxStyle.DropDownList;
            _cmbProfiles.FlatStyle = FlatStyle.Flat;
            _cmbProfiles.BackColor = Color.FromArgb(28, 30, 36);
            _cmbProfiles.ForeColor = Color.FromArgb(242, 244, 248);
            _cmbProfiles.Font = new Font("Segoe UI", 9f);
            _cmbProfiles.Location = new Point(S(50), S(52));
            _cmbProfiles.Size = new Size(S(254), S(28));
            _cmbProfiles.SelectedIndexChanged += CmbProfiles_SelectedIndexChanged;
            Controls.Add(_cmbProfiles);

            _btnNew = new Button();
            _btnNew.Text = "+ Nueva";
            _btnNew.FlatStyle = FlatStyle.Flat;
            _btnNew.FlatAppearance.BorderSize = 1;
            _btnNew.FlatAppearance.BorderColor = Color.FromArgb(52, 54, 64);
            _btnNew.BackColor = Color.FromArgb(28, 30, 36);
            _btnNew.ForeColor = Color.FromArgb(52, 211, 153);
            _btnNew.Font = new Font("Segoe UI Semibold", 8.5f, FontStyle.Bold);
            _btnNew.Location = new Point(S(314), S(51));
            _btnNew.Size = new Size(S(88), S(28));
            _btnNew.Cursor = Cursors.Hand;
            _btnNew.Click += BtnNew_Click;
            Controls.Add(_btnNew);

            _btnDelete = new Button();
            _btnDelete.Text = "Eliminar";
            _btnDelete.FlatStyle = FlatStyle.Flat;
            _btnDelete.FlatAppearance.BorderSize = 1;
            _btnDelete.FlatAppearance.BorderColor = Color.FromArgb(52, 54, 64);
            _btnDelete.BackColor = Color.FromArgb(28, 30, 36);
            _btnDelete.ForeColor = Color.FromArgb(248, 113, 113);
            _btnDelete.Font = new Font("Segoe UI", 8.5f);
            _btnDelete.Location = new Point(S(410), S(51));
            _btnDelete.Size = new Size(S(88), S(28));
            _btnDelete.Cursor = Cursors.Hand;
            _btnDelete.Click += BtnDelete_Click;
            Controls.Add(_btnDelete);

            Button btnReset = new Button();
            btnReset.Text = "Restablecer";
            btnReset.FlatStyle = FlatStyle.Flat;
            btnReset.FlatAppearance.BorderSize = 1;
            btnReset.FlatAppearance.BorderColor = Color.FromArgb(52, 54, 64);
            btnReset.BackColor = Color.FromArgb(28, 30, 36);
            btnReset.ForeColor = Color.FromArgb(205, 210, 220);
            btnReset.Font = new Font("Segoe UI", 8.8f);
            btnReset.Location = new Point(S(284), S(376));
            btnReset.Size = new Size(S(104), S(32));
            btnReset.Cursor = Cursors.Hand;
            btnReset.Click += delegate
            {
                List<CurvePoint> pts = CurrentPoints();
                pts.Clear();
                if (_profiles[_selectedIndex].Name.Contains("75"))
                    pts.AddRange(Program.Max75Curve());
                else
                    pts.AddRange(Program.DefaultCurve());
                Invalidate();
            };
            Controls.Add(btnReset);

            Button btnSave = new Button();
            btnSave.Text = "Guardar";
            btnSave.FlatStyle = FlatStyle.Flat;
            btnSave.FlatAppearance.BorderSize = 0;
            btnSave.BackColor = Color.FromArgb(16, 185, 129);
            btnSave.ForeColor = Color.FromArgb(12, 18, 16);
            btnSave.Font = new Font("Segoe UI Semibold", 9f, FontStyle.Bold);
            btnSave.Location = new Point(S(398), S(376));
            btnSave.Size = new Size(S(104), S(32));
            btnSave.Cursor = Cursors.Hand;
            btnSave.Click += delegate
            {
                for (int i = 0; i < _profiles.Count; i++) _profiles[i].Points.Sort();
                if (_onSave != null) _onSave(_profiles, _selectedIndex);
                Close();
            };
            Controls.Add(btnSave);

            RefreshCombo();
        }

        private List<CurvePoint> CurrentPoints()
        {
            return _profiles[_selectedIndex].Points;
        }

        private void RefreshCombo()
        {
            _updatingCombo = true;
            _cmbProfiles.Items.Clear();
            for (int i = 0; i < _profiles.Count; i++)
            {
                _cmbProfiles.Items.Add(_profiles[i].Name);
            }
            _cmbProfiles.SelectedIndex = _selectedIndex;
            _btnDelete.Enabled = _profiles.Count > 1;
            _updatingCombo = false;
        }

        private void CmbProfiles_SelectedIndexChanged(object sender, EventArgs e)
        {
            if (_updatingCombo) return;
            if (_cmbProfiles.SelectedIndex >= 0 && _cmbProfiles.SelectedIndex < _profiles.Count)
            {
                _selectedIndex = _cmbProfiles.SelectedIndex;
                _dragIndex = -1;
                _hoverIndex = -1;
                Invalidate();
            }
        }

        private void BtnNew_Click(object sender, EventArgs e)
        {
            string defaultName = "Curva " + (_profiles.Count + 1);
            string name = PromptProfileName(_scale, defaultName);
            if (!string.IsNullOrEmpty(name))
            {
                List<CurvePoint> copy = new List<CurvePoint>(CurrentPoints());
                _profiles.Add(new CurveProfile(name, copy));
                _selectedIndex = _profiles.Count - 1;
                RefreshCombo();
                Invalidate();
            }
        }

        private void BtnDelete_Click(object sender, EventArgs e)
        {
            if (_profiles.Count <= 1) return;
            _profiles.RemoveAt(_selectedIndex);
            _selectedIndex = Math.Max(0, _selectedIndex - 1);
            RefreshCombo();
            Invalidate();
        }

        private static string PromptProfileName(float scale, string initial)
        {
            using (Form dlg = new Form())
            {
                dlg.FormBorderStyle = FormBorderStyle.None;
                dlg.StartPosition = FormStartPosition.CenterParent;
                dlg.BackColor = Color.FromArgb(24, 26, 32);
                dlg.ForeColor = Color.White;
                dlg.ClientSize = new Size((int)Math.Round(300 * scale), (int)Math.Round(126 * scale));

                Label lbl = new Label();
                lbl.Text = "Nombre del nuevo perfil:";
                lbl.Font = new Font("Segoe UI", 9.5f);
                lbl.ForeColor = Color.FromArgb(225, 230, 240);
                lbl.Location = new Point((int)Math.Round(16 * scale), (int)Math.Round(14 * scale));
                lbl.AutoSize = true;
                dlg.Controls.Add(lbl);

                TextBox tb = new TextBox();
                tb.Text = initial;
                tb.BackColor = Color.FromArgb(36, 38, 46);
                tb.ForeColor = Color.White;
                tb.BorderStyle = BorderStyle.FixedSingle;
                tb.Font = new Font("Segoe UI", 9.5f);
                tb.Location = new Point((int)Math.Round(16 * scale), (int)Math.Round(42 * scale));
                tb.Size = new Size((int)Math.Round(268 * scale), (int)Math.Round(26 * scale));
                dlg.Controls.Add(tb);

                Button btnCancel = new Button();
                btnCancel.Text = "Cancelar";
                btnCancel.FlatStyle = FlatStyle.Flat;
                btnCancel.FlatAppearance.BorderSize = 1;
                btnCancel.FlatAppearance.BorderColor = Color.FromArgb(52, 54, 64);
                btnCancel.BackColor = Color.FromArgb(32, 34, 42);
                btnCancel.ForeColor = Color.FromArgb(200, 204, 214);
                btnCancel.Location = new Point((int)Math.Round(114 * scale), (int)Math.Round(82 * scale));
                btnCancel.Size = new Size((int)Math.Round(80 * scale), (int)Math.Round(28 * scale));
                btnCancel.DialogResult = DialogResult.Cancel;
                dlg.Controls.Add(btnCancel);

                Button btnOk = new Button();
                btnOk.Text = "Crear";
                btnOk.FlatStyle = FlatStyle.Flat;
                btnOk.FlatAppearance.BorderSize = 0;
                btnOk.BackColor = Color.FromArgb(16, 185, 129);
                btnOk.ForeColor = Color.FromArgb(12, 18, 16);
                btnOk.Font = new Font("Segoe UI Semibold", 9f, FontStyle.Bold);
                btnOk.Location = new Point((int)Math.Round(204 * scale), (int)Math.Round(82 * scale));
                btnOk.Size = new Size((int)Math.Round(80 * scale), (int)Math.Round(28 * scale));
                btnOk.DialogResult = DialogResult.OK;
                dlg.Controls.Add(btnOk);

                dlg.AcceptButton = btnOk;
                dlg.CancelButton = btnCancel;
                dlg.Paint += delegate(object s, PaintEventArgs pe)
                {
                    using (Pen p = new Pen(Color.FromArgb(52, 56, 68), 1f))
                    {
                        pe.Graphics.DrawRectangle(p, 0, 0, dlg.Width - 1, dlg.Height - 1);
                    }
                };

                if (dlg.ShowDialog() == DialogResult.OK)
                {
                    return CurveProfile.SanitizeName(tb.Text);
                }
                return null;
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try
            {
                int pref = DWMWCP_ROUND;
                DwmSetWindowAttribute(Handle, DWMWA_WINDOW_CORNER_PREFERENCE, ref pref, sizeof(int));
            }
            catch { }
        }

        public void UpdateLiveTemp(int temp)
        {
            _cpuTemp = temp;
            Invalidate();
        }

        public void UpdateLive(int temp, List<CurveProfile> profiles, int activeIdx)
        {
            _cpuTemp = temp;
            _profiles.Clear();
            for (int i = 0; i < profiles.Count; i++)
                _profiles.Add(profiles[i].Clone());
            _selectedIndex = Math.Max(0, Math.Min(_profiles.Count - 1, activeIdx));
            RefreshCombo();
            Invalidate();
        }

        private Rectangle GraphRect()
        {
            return new Rectangle(S(50), S(92), S(448), S(234));
        }

        private PointF ToScreen(CurvePoint p, Rectangle g)
        {
            float x = g.Left + ((p.Temp - 30f) / 70f) * g.Width;
            float y = g.Bottom - (p.Percent / 100f) * g.Height;
            return new PointF(x, y);
        }

        private CurvePoint FromScreen(int mx, int my, Rectangle g)
        {
            float rx = (float)(mx - g.Left) / Math.Max(1, g.Width);
            float ry = (float)(g.Bottom - my) / Math.Max(1, g.Height);
            int temp = (int)Math.Round(30f + rx * 70f);
            int pct = (int)Math.Round(ry * 100f);
            return new CurvePoint(temp, pct);
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            Rectangle gr = GraphRect();
            List<CurvePoint> pts = CurrentPoints();
            float hitR = Sf(11f);
            int hit = -1;
            for (int i = 0; i < pts.Count; i++)
            {
                PointF sp = ToScreen(pts[i], gr);
                float dx = e.X - sp.X;
                float dy = e.Y - sp.Y;
                if (dx * dx + dy * dy <= hitR * hitR)
                {
                    hit = i;
                    break;
                }
            }

            if (e.Button == MouseButtons.Left && hit >= 0)
            {
                _dragIndex = hit;
            }
            else if (e.Button == MouseButtons.Right && hit >= 0)
            {
                if (pts.Count > 2)
                {
                    pts.RemoveAt(hit);
                    _hoverIndex = -1;
                    Invalidate();
                }
            }
            else if (e.Button == MouseButtons.Left && e.Y < S(48))
            {
                _draggingWindow = true;
                _dragOffset = e.Location;
            }
            base.OnMouseDown(e);
        }

        protected override void OnMouseDoubleClick(MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
            {
                Rectangle gr = GraphRect();
                List<CurvePoint> pts = CurrentPoints();
                if (gr.Contains(e.Location) && pts.Count < 10)
                {
                    CurvePoint np = FromScreen(e.X, e.Y, gr);
                    pts.Add(np);
                    pts.Sort();
                    Invalidate();
                }
            }
            base.OnMouseDoubleClick(e);
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            if (_draggingWindow)
            {
                Point p = PointToScreen(e.Location);
                Location = new Point(p.X - _dragOffset.X, p.Y - _dragOffset.Y);
                return;
            }

            Rectangle gr = GraphRect();
            List<CurvePoint> pts = CurrentPoints();
            if (_dragIndex >= 0 && _dragIndex < pts.Count)
            {
                CurvePoint np = FromScreen(e.X, e.Y, gr);
                pts[_dragIndex] = np;
                Invalidate();
            }
            else
            {
                float hitR = Sf(11f);
                int hit = -1;
                for (int i = 0; i < pts.Count; i++)
                {
                    PointF sp = ToScreen(pts[i], gr);
                    float dx = e.X - sp.X;
                    float dy = e.Y - sp.Y;
                    if (dx * dx + dy * dy <= hitR * hitR)
                    {
                        hit = i;
                        break;
                    }
                }
                if (hit != _hoverIndex)
                {
                    _hoverIndex = hit;
                    Cursor = hit >= 0 ? Cursors.SizeAll : Cursors.Default;
                    Invalidate();
                }
            }
            base.OnMouseMove(e);
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            _draggingWindow = false;
            if (_dragIndex >= 0)
            {
                _dragIndex = -1;
                CurrentPoints().Sort();
                Invalidate();
            }
            base.OnMouseUp(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;

            using (Pen outerBorder = new Pen(Color.FromArgb(44, 46, 54), 1f))
            {
                g.DrawRectangle(outerBorder, 0, 0, Width - 1, Height - 1);
            }

            using (Font titleF = new Font("Segoe UI Semibold", 11.5f, FontStyle.Bold))
            using (SolidBrush whiteB = new SolidBrush(Color.FromArgb(242, 244, 248)))
            using (SolidBrush greenB = new SolidBrush(Color.FromArgb(52, 211, 153)))
            {
                string t = "Perfiles de Curva";
                SizeF sz = g.MeasureString(t, titleF, PointF.Empty, StringFormat.GenericTypographic);
                g.DrawString(t, titleF, whiteB, S(18), S(14), StringFormat.GenericTypographic);
                g.DrawString(".", titleF, greenB, S(18) + sz.Width, S(14), StringFormat.GenericTypographic);
            }

            List<CurvePoint> sorted = new List<CurvePoint>(CurrentPoints());
            sorted.Sort();
            int targetNow = Program.EvaluateCurve(sorted, _cpuTemp);
            using (Font badgeF = new Font("Segoe UI Semibold", 8.5f, FontStyle.Bold))
            using (SolidBrush badgeB = new SolidBrush(Color.FromArgb(52, 211, 153)))
            {
                StringFormat rf = new StringFormat { Alignment = StringAlignment.Far };
                g.DrawString(string.Format("CPU: {0} °C  →  {1}%", _cpuTemp, targetNow), badgeF, badgeB, S(468), S(16), rf);
            }

            Rectangle gr = GraphRect();
            using (SolidBrush cardB = new SolidBrush(Color.FromArgb(26, 26, 30)))
            using (Pen borderP = new Pen(Color.FromArgb(44, 46, 54), 1f))
            {
                g.FillRectangle(cardB, gr);
                g.DrawRectangle(borderP, gr);
            }

            using (Pen gridP = new Pen(Color.FromArgb(36, 38, 44), 1f))
            using (Font axisF = new Font("Segoe UI", 7.5f))
            using (SolidBrush axisB = new SolidBrush(Color.FromArgb(130, 134, 144)))
            {
                StringFormat ySf = new StringFormat { Alignment = StringAlignment.Far, LineAlignment = StringAlignment.Center };
                for (int pct = 0; pct <= 100; pct += 25)
                {
                    float y = gr.Bottom - (pct / 100f) * gr.Height;
                    if (pct > 0 && pct < 100) g.DrawLine(gridP, gr.Left, y, gr.Right, y);
                    g.DrawString(pct + "%", axisF, axisB, gr.Left - S(6), y, ySf);
                }

                StringFormat xSf = new StringFormat { Alignment = StringAlignment.Center };
                for (int temp = 30; temp <= 100; temp += 10)
                {
                    float x = gr.Left + ((temp - 30f) / 70f) * gr.Width;
                    if (temp > 30 && temp < 100) g.DrawLine(gridP, x, gr.Top, x, gr.Bottom);
                    g.DrawString(temp + "°", axisF, axisB, x, gr.Bottom + S(5), xSf);
                }
            }

            if (sorted.Count >= 2)
            {
                PointF[] linePts = new PointF[sorted.Count + 2];
                linePts[0] = new PointF(gr.Left, gr.Bottom - (sorted[0].Percent / 100f) * gr.Height);
                for (int i = 0; i < sorted.Count; i++)
                {
                    linePts[i + 1] = ToScreen(sorted[i], gr);
                }
                linePts[sorted.Count + 1] = new PointF(gr.Right, gr.Bottom - (sorted[sorted.Count - 1].Percent / 100f) * gr.Height);

                PointF[] polyPts = new PointF[linePts.Length + 2];
                linePts.CopyTo(polyPts, 0);
                polyPts[polyPts.Length - 2] = new PointF(gr.Right, gr.Bottom);
                polyPts[polyPts.Length - 1] = new PointF(gr.Left, gr.Bottom);

                using (LinearGradientBrush areaB = new LinearGradientBrush(
                    new Rectangle(gr.Left, gr.Top, Math.Max(2, gr.Width), Math.Max(2, gr.Height)),
                    Color.FromArgb(62, 52, 211, 153),
                    Color.FromArgb(6, 52, 211, 153),
                    90f))
                using (Pen curveP = new Pen(Color.FromArgb(52, 211, 153), Math.Max(2f, 2.2f * _scale)))
                {
                    g.FillPolygon(areaB, polyPts);
                    g.DrawLines(curveP, linePts);
                }
            }

            float clampedT = Math.Max(30f, Math.Min(100f, _displayTemp));
            int livePct = Program.EvaluateCurve(sorted, (int)Math.Round(_displayTemp));
            float tx = gr.Left + ((clampedT - 30f) / 70f) * gr.Width;
            float ty = gr.Bottom - (livePct / 100f) * gr.Height;
            using (Pen tempLine = new Pen(Color.FromArgb(90, 255, 255, 255), 1f))
            {
                tempLine.DashStyle = DashStyle.Dash;
                g.DrawLine(tempLine, tx, gr.Top, tx, gr.Bottom);
            }

            // Animated live CPU temperature pulse ring
            float pulse = 0.5f + 0.5f * (float)Math.Sin(_pulsePhase);
            float pulseR = Sf(5.5f) + pulse * Sf(6.5f);
            int pulseAlpha = (int)Math.Round(135f * (1f - pulse * 0.78f));
            using (SolidBrush pulseBrush = new SolidBrush(Color.FromArgb(pulseAlpha, 56, 189, 248)))
            {
                g.FillEllipse(pulseBrush, tx - pulseR, ty - pulseR, pulseR * 2f, pulseR * 2f);
            }
            using (SolidBrush tempDot = new SolidBrush(Color.FromArgb(56, 189, 248)))
            {
                float tr = Sf(4.5f);
                g.FillEllipse(tempDot, tx - tr, ty - tr, tr * 2, tr * 2);
            }

            List<CurvePoint> pts = CurrentPoints();
            for (int i = 0; i < pts.Count; i++)
            {
                PointF sp = ToScreen(pts[i], gr);
                bool active = (i == _dragIndex || i == _hoverIndex);
                float focus = i < _nodeFocus.Length ? _nodeFocus[i] : (active ? 1f : 0f);
                float r = Sf(5.5f + focus * 1.8f);

                if (focus > 0.02f)
                {
                    float glowR = r + Sf(3.5f * focus);
                    int glowA = (int)Math.Round(focus * 85f);
                    using (SolidBrush glowB = new SolidBrush(Color.FromArgb(glowA, 52, 211, 153)))
                    {
                        g.FillEllipse(glowB, sp.X - glowR, sp.Y - glowR, glowR * 2f, glowR * 2f);
                    }
                }

                using (SolidBrush nb = new SolidBrush(Color.White))
                using (Pen np = new Pen(Color.FromArgb(52, 211, 153), Math.Max(1.8f, (2f + focus * 0.5f) * _scale)))
                {
                    g.FillEllipse(nb, sp.X - r, sp.Y - r, r * 2, r * 2);
                    g.DrawEllipse(np, sp.X - r, sp.Y - r, r * 2, r * 2);
                }

                if (active)
                {
                    string lbl = string.Format("{0}°C • {1}%", pts[i].Temp, pts[i].Percent);
                    using (Font lf = new Font("Segoe UI Semibold", 8f, FontStyle.Bold))
                    using (SolidBrush lbg = new SolidBrush(Color.FromArgb(228, 18, 18, 22)))
                    using (Pen lborder = new Pen(Color.FromArgb(70, 52, 211, 153), 1f))
                    using (SolidBrush lfg = new SolidBrush(Color.White))
                    {
                        SizeF lsz = g.MeasureString(lbl, lf);
                        float lx = Math.Max(gr.Left, Math.Min(gr.Right - lsz.Width - S(6), sp.X - lsz.Width / 2f));
                        float ly = sp.Y - lsz.Height - S(13);
                        if (ly < gr.Top) ly = sp.Y + S(13);
                        RectangleF tipRect = new RectangleF(lx - S(4), ly - S(2), lsz.Width + S(8), lsz.Height + S(4));
                        g.FillRectangle(lbg, tipRect);
                        g.DrawRectangle(lborder, tipRect.X, tipRect.Y, tipRect.Width, tipRect.Height);
                        g.DrawString(lbl, lf, lfg, lx, ly);
                    }
                }
            }

            using (Pen divP = new Pen(Color.FromArgb(36, 36, 40), 1f))
            {
                g.DrawLine(divP, 0, S(362), Width, S(362));
            }
            using (Font hintF = new Font("Segoe UI", 8f))
            using (SolidBrush hintB = new SolidBrush(Color.FromArgb(130, 134, 144)))
            {
                g.DrawString("Arrastrá • Doble clic: + • Clic der.: −", hintF, hintB, S(18), S(384));
            }
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            _fadeProgress = 0f;
            _animClock.Restart();
            _lastAnimMs = 0;
            _animTimer.Start();
        }

        private void AnimTimer_Tick(object sender, EventArgs e)
        {
            long now = _animClock.ElapsedMilliseconds;
            float dt = (now - _lastAnimMs) / 1000f;
            _lastAnimMs = now;
            if (dt <= 0f) dt = 0.016f;
            if (dt > 0.05f) dt = 0.05f;

            if (_fadeProgress < 1f)
            {
                _fadeProgress += dt / 0.16f;
                if (_fadeProgress > 1f) _fadeProgress = 1f;
                Opacity = AnimMath.EaseOutCubic(_fadeProgress);
            }

            _displayTemp = AnimMath.Damp(_displayTemp, (float)_cpuTemp, 8f, dt);
            _pulsePhase = (_pulsePhase + dt * 3.2f) % (float)(Math.PI * 2.0);

            int count = Math.Min(_nodeFocus.Length, CurrentPoints().Count);
            for (int i = 0; i < count; i++)
            {
                float tgt = (i == _dragIndex || i == _hoverIndex) ? 1f : 0f;
                _nodeFocus[i] = AnimMath.Damp(_nodeFocus[i], tgt, 18f, dt);
            }

            Invalidate();
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            _animTimer.Stop();
            _animTimer.Dispose();
            _animClock.Stop();
            base.OnFormClosed(e);
        }
    }

    // =========================================================================
    // DPI-Scaled Sleek 0-100% Slider with Smooth Thumb Glow & Transitions
    // =========================================================================
    class ModernSlider : Control
    {
        private int _value = 50;
        private float _displayValue = 50f;
        private bool _accentActive = false;
        private float _accentBlend = 0f;
        private bool _isHovered = false;
        private float _hoverBlend = 0f;
        private float _dragBlend = 0f;

        private readonly float _scale;
        private readonly System.Windows.Forms.Timer _animTimer;
        private readonly Stopwatch _clock = new Stopwatch();
        private long _lastMs = 0;

        public bool IsDragging { get; private set; }
        public event EventHandler ValueChanged;

        public bool AccentActive
        {
            get { return _accentActive; }
            set
            {
                if (_accentActive != value)
                {
                    _accentActive = value;
                    StartAnim();
                }
            }
        }

        public int Value
        {
            get { return _value; }
            set
            {
                int clamped = Math.Max(0, Math.Min(100, value));
                if (_value != clamped)
                {
                    _value = clamped;
                    if (IsDragging) _displayValue = clamped;
                    StartAnim();
                    if (ValueChanged != null) ValueChanged(this, EventArgs.Empty);
                }
            }
        }

        public void SetValueSilently(int value)
        {
            int clamped = Math.Max(0, Math.Min(100, value));
            if (_value != clamped)
            {
                _value = clamped;
                StartAnim();
            }
        }

        public ModernSlider(float scale)
        {
            _scale = scale;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.SupportsTransparentBackColor, true);
            BackColor = Color.FromArgb(28, 28, 32);
            Cursor = Cursors.Hand;

            _animTimer = new System.Windows.Forms.Timer();
            _animTimer.Interval = 16;
            _animTimer.Tick += AnimTimer_Tick;
        }

        private void StartAnim()
        {
            if (!_clock.IsRunning)
            {
                _clock.Restart();
                _lastMs = 0;
            }
            if (!_animTimer.Enabled) _animTimer.Start();
            Invalidate();
        }

        private void AnimTimer_Tick(object sender, EventArgs e)
        {
            long now = _clock.ElapsedMilliseconds;
            float dt = (now - _lastMs) / 1000f;
            _lastMs = now;
            if (dt <= 0f) dt = 0.016f;
            if (dt > 0.05f) dt = 0.05f;

            float tgtVal = (float)_value;
            if (IsDragging)
                _displayValue = tgtVal;
            else
                _displayValue = AnimMath.Damp(_displayValue, tgtVal, 18f, dt);

            float tgtAccent = _accentActive ? 1f : 0f;
            float tgtHover = _isHovered ? 1f : 0f;
            float tgtDrag = IsDragging ? 1f : 0f;

            _accentBlend = AnimMath.Damp(_accentBlend, tgtAccent, 14f, dt);
            _hoverBlend = AnimMath.Damp(_hoverBlend, tgtHover, 18f, dt);
            _dragBlend = AnimMath.Damp(_dragBlend, tgtDrag, 20f, dt);

            bool settled = Math.Abs(_displayValue - tgtVal) < 0.08f
                && Math.Abs(_accentBlend - tgtAccent) < 0.008f
                && Math.Abs(_hoverBlend - tgtHover) < 0.008f
                && Math.Abs(_dragBlend - tgtDrag) < 0.008f;

            if (settled)
            {
                _displayValue = tgtVal;
                _accentBlend = tgtAccent;
                _hoverBlend = tgtHover;
                _dragBlend = tgtDrag;
                _animTimer.Stop();
                _clock.Stop();
            }

            Invalidate();
        }

        protected override void OnMouseEnter(EventArgs e)
        {
            _isHovered = true;
            StartAnim();
            base.OnMouseEnter(e);
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            _isHovered = false;
            StartAnim();
            base.OnMouseLeave(e);
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
            {
                IsDragging = true;
                UpdateFromMouse(e.X);
                StartAnim();
            }
            base.OnMouseDown(e);
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            if (IsDragging)
            {
                UpdateFromMouse(e.X);
            }
            base.OnMouseMove(e);
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            IsDragging = false;
            StartAnim();
            base.OnMouseUp(e);
        }

        private void UpdateFromMouse(int mouseX)
        {
            int pad = (int)Math.Round(10 * _scale);
            int usable = Math.Max(1, Width - pad * 2);
            double ratio = (double)(mouseX - pad) / usable;
            Value = (int)Math.Round(ratio * 100.0);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;

            int pad = (int)Math.Round(10 * _scale);
            int trackHeight = Math.Max(4, (int)Math.Round(6 * _scale));
            int trackY = (Height - trackHeight) / 2;
            int trackW = Width - pad * 2;

            using (SolidBrush bgBrush = new SolidBrush(Color.FromArgb(46, 48, 56)))
            using (GraphicsPath bgPath = PillPath(pad, trackY, trackW, trackHeight))
            {
                g.FillPath(bgBrush, bgPath);
            }

            float fillWf = trackW * (_displayValue / 100f);
            int fillW = (int)Math.Round(fillWf);
            if (fillW > 0)
            {
                int actualW = Math.Max(trackHeight, fillW);
                using (GraphicsPath fillPath = PillPath(pad, trackY, actualW, trackHeight))
                {
                    Color startCol = AnimMath.LerpColor(Color.FromArgb(95, 100, 112), Color.FromArgb(14, 165, 233), _accentBlend);
                    Color endCol = AnimMath.LerpColor(Color.FromArgb(105, 110, 122), Color.FromArgb(56, 189, 248), _accentBlend);
                    using (LinearGradientBrush grad = new LinearGradientBrush(
                        new Rectangle(pad, trackY, actualW, trackHeight),
                        startCol,
                        endCol,
                        0f))
                    {
                        g.FillPath(grad, fillPath);
                    }
                }
            }

            float thumbCx = pad + fillWf;
            float thumbCy = Height / 2f;
            float emphasis = Math.Max(_hoverBlend * 0.65f, _dragBlend);
            Color ringColor = AnimMath.LerpColor(Color.FromArgb(110, 115, 128), Color.FromArgb(56, 189, 248), _accentBlend);

            if (emphasis > 0.01f)
            {
                float glowR = (8.5f + emphasis * 3.8f) * _scale;
                int glowAlpha = (int)Math.Round(emphasis * (55f + _accentBlend * 35f));
                using (SolidBrush glowBrush = new SolidBrush(Color.FromArgb(glowAlpha, ringColor)))
                {
                    g.FillEllipse(glowBrush, thumbCx - glowR, thumbCy - glowR, glowR * 2f, glowR * 2f);
                }
            }

            float thumbSize = (13.5f + _hoverBlend * 1.4f + _dragBlend * 1.4f) * _scale;
            float half = thumbSize / 2f;

            using (SolidBrush thumbBrush = new SolidBrush(Color.White))
            using (Pen thumbBorder = new Pen(ringColor, Math.Max(1.5f, (1.8f + _dragBlend * 0.4f) * _scale)))
            {
                g.FillEllipse(thumbBrush, thumbCx - half, thumbCy - half, thumbSize, thumbSize);
                g.DrawEllipse(thumbBorder, thumbCx - half, thumbCy - half, thumbSize, thumbSize);
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                _animTimer.Stop();
                _animTimer.Dispose();
            }
            base.Dispose(disposing);
        }

        private static GraphicsPath PillPath(int x, int y, int w, int h)
        {
            GraphicsPath path = new GraphicsPath();
            if (w <= h)
            {
                path.AddEllipse(x, y, h, h);
                return path;
            }
            path.AddArc(x, y, h, h, 90, 180);
            path.AddArc(x + w - h, y, h, h, 270, 180);
            path.CloseFigure();
            return path;
        }
    }

    // =========================================================================
    // Dark Context Menu Renderer
    // =========================================================================
    class DarkMenuRenderer : ToolStripProfessionalRenderer
    {
        public DarkMenuRenderer() : base(new DarkColorTable()) { }
    }

    class DarkColorTable : ProfessionalColorTable
    {
        public override Color MenuItemSelected { get { return Color.FromArgb(44, 46, 54); } }
        public override Color MenuItemBorder { get { return Color.FromArgb(44, 46, 54); } }
        public override Color MenuBorder { get { return Color.FromArgb(44, 44, 50); } }
        public override Color ToolStripDropDownBackground { get { return Color.FromArgb(24, 24, 28); } }
        public override Color ImageMarginGradientBegin { get { return Color.FromArgb(24, 24, 28); } }
        public override Color ImageMarginGradientMiddle { get { return Color.FromArgb(24, 24, 28); } }
        public override Color ImageMarginGradientEnd { get { return Color.FromArgb(24, 24, 28); } }
        public override Color SeparatorDark { get { return Color.FromArgb(44, 44, 50); } }
        public override Color SeparatorLight { get { return Color.FromArgb(44, 44, 50); } }
    }
}

