using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Classroom : Form
{
    const string Home = "http://127.0.0.1:8766/";
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };

    [STAThread]
    static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Classroom());
    }

    Classroom()
    {
        Text = "강의여백";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(1200, 820);
        StartPosition = FormStartPosition.CenterScreen;
        Controls.Add(view);
        Shown += async (sender, args) => {
            try { await OpenClassroom(); }
            catch (Exception error) {
                if (!IsDisposed) { MessageBox.Show(this, error.Message, Text); Close(); }
            }
        };
    }

    static async Task<bool> Ready()
    {
        try {
            using (var client = new WebClient()) {
                client.Proxy = null;
                return (await client.DownloadStringTaskAsync(Home + "api/health")).Contains("\"app\":\"classroom\"");
            }
        } catch (WebException) { return false; }
    }

    static bool Local(Uri url) { return url.GetLeftPart(UriPartial.Authority) == Home.TrimEnd('/'); }

    static void OpenExternal(Uri url)
    {
        if (url.Scheme == Uri.UriSchemeHttps || url.Scheme == Uri.UriSchemeHttp)
            Process.Start(new ProcessStartInfo(url.AbsoluteUri) { UseShellExecute = true });
    }

    async Task OpenClassroom()
    {
        if (!await Ready()) {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            bool packaged = File.Exists(Path.Combine(root, "runtime", "pythonw.exe"));
            if (!packaged) root = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "classroom-root.txt")).Trim();
            using (Process.Start(new ProcessStartInfo(Path.Combine(root, packaged ? @"runtime\pythonw.exe" : @".venv\Scripts\pythonw.exe"),
                "\"" + Path.Combine(root, "desktop_launcher.py") + "\" --supervise") {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true
            })) {}
            for (int i = 0; i < 100 && !await Ready(); i++) await Task.Delay(350);
            if (!await Ready()) throw new InvalidOperationException("강의여백 서버에 연결할 수 없습니다.");
        }
        if (IsDisposed) return;
        var profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LectureMarginClassroom", "WebView2");
        await view.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(null, profile));
        var browser = view.CoreWebView2;
        browser.Settings.AreHostObjectsAllowed = false;
        browser.NavigationStarting += (s, e) => {
            Uri url;
            if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out url) || !Local(url)) {
                e.Cancel = true;
                if (url != null) OpenExternal(url);
            }
        };
        browser.NewWindowRequested += (s, e) => {
            Uri url;
            if (Uri.TryCreate(e.Uri, UriKind.Absolute, out url) && !Local(url)) {
                e.Handled = true; OpenExternal(url);
            }
        };
        browser.Navigate(Home);
    }
}
