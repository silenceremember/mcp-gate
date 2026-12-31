using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("MCP Gate Setup")]
[assembly: AssemblyProduct("MCP Gate")]
[assembly: AssemblyVersion("0.2.0.0")]

internal static class Setup
{
    const string Title = "MCP Gate";
    const string Python = "runtime-3.14.11";

    // The two archives contain only flat files from the build allowlist.
    static void Extract(string resource, string folder)
    {
        Directory.CreateDirectory(folder);
        if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("The installation folder cannot be a link.");
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
        {
            foreach (var entry in zip.Entries)
            {
                if (entry.Name != entry.FullName || entry.Name.Contains(":") ||
                    entry.Name == "." || entry.Name == "..")
                    throw new InvalidDataException("Unexpected file in the installer.");
                var path = Path.Combine(folder, entry.Name);
                if (File.Exists(path))
                {
                    if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("Cannot update a linked file.");
                    if (entry.Name == "settings.json" || SameContent(entry, path)) continue;
                }
                var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                try
                {
                    using (var input = entry.Open())
                    using (var output = File.Open(tmp, FileMode.CreateNew, FileAccess.Write))
                        input.CopyTo(output);
                    if (File.Exists(path)) File.Replace(tmp, path, null);
                    else File.Move(tmp, path);
                }
                finally { File.Delete(tmp); }
            }
        }
    }

    static bool SameContent(ZipArchiveEntry entry, string path)
    {
        if (new FileInfo(path).Length != entry.Length) return false;
        using (var hash = System.Security.Cryptography.SHA256.Create())
        using (var a = entry.Open())
        using (var b = File.OpenRead(path))
            return Convert.ToBase64String(hash.ComputeHash(a)) ==
                   Convert.ToBase64String(hash.ComputeHash(b));
    }

    static string Install()
    {
        string home = Environment.GetEnvironmentVariable("CODEX_HOME");
        if (String.IsNullOrEmpty(home))
            home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
        home = Path.GetFullPath(home);
        if (!File.Exists(Path.Combine(home, "config.toml")))
            throw new IOException("Codex config.toml was not found. Open Codex and configure a local MCP server first.");

        var root = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), Title);
        var runtime = Path.Combine(root, Python);
        if (Directory.Exists(root) && (File.GetAttributes(root) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("The installation folder cannot be a link.");
        Extract("python.zip", runtime);
        Extract("gate.zip", root);
        var info = new ProcessStartInfo(Path.Combine(runtime, "python.exe"),
            "-I -S -B -X utf8 configure.py");
        info.WorkingDirectory = root;
        info.EnvironmentVariables["CODEX_HOME"] = home;
        info.CreateNoWindow = true;
        info.UseShellExecute = false;
        info.RedirectStandardOutput = true;
        info.StandardOutputEncoding = Encoding.UTF8;
        using (var process = Process.Start(info))
        {
            var result = process.StandardOutput.ReadToEnd().Trim();
            process.WaitForExit();
            if (process.ExitCode != 0 || result.Length == 0)
                throw new IOException(result.Length == 0 ? "Could not configure Codex." : result);
            return result;
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = args.Length == 1 && args[0] == "--quiet";
        try
        {
            using (var mutex = new Mutex(false, @"Local\MCPGateSetup"))
            {
                try
                {
                    if (!mutex.WaitOne(0)) throw new IOException("Setup is already running.");
                }
                catch (AbandonedMutexException) {}
                try
                {
                    var summary = Install();
                    if (!quiet)
                        MessageBox.Show(summary, Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return 0;
                }
                finally { mutex.ReleaseMutex(); }
            }
        }
        catch (Exception ex)
        {
            if (!quiet)
                MessageBox.Show(ex.Message, Title + " setup failed", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
