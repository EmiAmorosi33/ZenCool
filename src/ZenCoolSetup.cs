using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ZenCoolSetup
{
    static class Program
    {
        private const string AppName = "ZenCool";
        private const string ServiceName = "ZenCoolService";

        [STAThread]
        static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool uninstall = args.Length > 0 && args[0].Equals("--uninstall", StringComparison.OrdinalIgnoreCase);

            if (!IsAdministrator())
            {
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo(Assembly.GetExecutingAssembly().Location);
                    psi.Verb = "runas";
                    psi.Arguments = uninstall ? "--uninstall" : "";
                    Process.Start(psi);
                }
                catch
                {
                    MessageBox.Show(
                        "Se necesitan permisos de administrador para instalar el servicio de ZenCool.",
                        "ZenCool Instalador",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning);
                }
                return 0;
            }

            string installDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "ZenCool");

            if (uninstall)
            {
                Uninstall(installDir);
                return 0;
            }

            Install(installDir);
            return 0;
        }

        private static bool IsAdministrator()
        {
            WindowsIdentity id = WindowsIdentity.GetCurrent();
            WindowsPrincipal principal = new WindowsPrincipal(id);
            return principal.IsInRole(WindowsBuiltInRole.Administrator);
        }

        private static void Install(string installDir)
        {
            try
            {
                // Stop previous instances/services (including legacy AsusFanControlService if present)
                RunCmd("taskkill", "/f /im ZenCool.exe");
                RunCmd("taskkill", "/f /im AsusFanTray.exe");
                RunCmd("sc", "stop ZenCoolService");
                RunCmd("sc", "stop AsusFanControlService");
                Thread.Sleep(800);
                RunCmd("sc", "delete ZenCoolService");
                RunCmd("sc", "delete AsusFanControlService");
                Thread.Sleep(500);

                Directory.CreateDirectory(installDir);

                ExtractResource("ZenCool.exe", Path.Combine(installDir, "ZenCool.exe"));
                ExtractResource("AsusFanControl.exe", Path.Combine(installDir, "AsusFanControl.exe"));
                ExtractResource("AsusWinIO64.dll", Path.Combine(installDir, "AsusWinIO64.dll"));

                string exePath = Path.Combine(installDir, "ZenCool.exe");

                // Register Windows Service (NT AUTHORITY\SYSTEM, auto-start, no UAC prompts)
                string createArgs = string.Format(
                    "create {0} binPath= \"\\\"{1}\\\" --service\" start= auto DisplayName= \"ZenCool Fan Service\"",
                    ServiceName,
                    exePath);
                RunCmd("sc", createArgs);
                RunCmd("sc", string.Format("description {0} \"Control de ventiladores para notebooks ASUS sin UAC.\"", ServiceName));
                RunCmd("sc", string.Format("start {0}", ServiceName));

                // Register auto-start in user session (HKLM Run applies to all users cleanly)
                using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                {
                    if (key != null)
                    {
                        key.SetValue(AppName, "\"" + exePath + "\"");
                    }
                }

                // Remove legacy HKCU Run entry if present
                try
                {
                    using (RegistryKey hkcu = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                    {
                        if (hkcu != null) hkcu.DeleteValue("AsusFanTray", false);
                    }
                }
                catch { }

                // Launch ZenCool in the interactive user desktop session
                try
                {
                    Process.Start("explorer.exe", "\"" + exePath + "\"");
                }
                catch
                {
                    Process.Start(exePath);
                }

                MessageBox.Show(
                    "¡ZenCool se instaló correctamente!\n\n" +
                    "• Ubicación: " + installDir + "\n" +
                    "• Ya podés ver el ícono en la bandeja del sistema.\n" +
                    "• Se iniciará automáticamente cada vez que prendas Windows.",
                    "ZenCool",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Error al instalar ZenCool:\n" + ex.Message,
                    "ZenCool Error",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private static void Uninstall(string installDir)
        {
            try
            {
                RunCmd("taskkill", "/f /im ZenCool.exe");
                RunCmd("sc", "stop ZenCoolService");
                Thread.Sleep(800);
                RunCmd("sc", "delete ZenCoolService");

                using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                {
                    if (key != null) key.DeleteValue(AppName, false);
                }

                if (Directory.Exists(installDir))
                {
                    try { Directory.Delete(installDir, true); } catch { }
                }

                MessageBox.Show(
                    "ZenCool fue desinstalado correctamente.",
                    "ZenCool",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Error al desinstalar ZenCool:\n" + ex.Message,
                    "ZenCool Error",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private static void ExtractResource(string resourceName, string targetPath)
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            using (Stream s = asm.GetManifestResourceStream(resourceName))
            {
                if (s == null) throw new Exception("Falta el recurso embebido: " + resourceName);
                using (FileStream fs = new FileStream(targetPath, FileMode.Create, FileAccess.Write))
                {
                    s.CopyTo(fs);
                }
            }
        }

        private static void RunCmd(string file, string args)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo(file, args);
                psi.CreateNoWindow = true;
                psi.UseShellExecute = false;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                using (Process p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(5000);
                }
            }
            catch { }
        }
    }
}
