// The window of the footage indexer: a queue of folders, one button, the time left. Closing it closes everything it started.
// Build: build.cmd (the C# compiler that is part of Windows, C# 5). Footage.exe sits beside indexer.py and job.py.
// Colours: cool white and ink, tape yellow only on the one next step. Segoe UI: the font of Windows itself.
using System; using System.Collections.Generic; using System.Diagnostics; using System.Drawing; using System.IO; using System.Linq;
using System.Runtime.InteropServices; using System.Text; using System.Text.RegularExpressions; using System.Windows.Forms;

class Row { public string Path, State = "Waiting"; public bool Bad; }

class Footage : Form {
    static readonly Color Ink = ColorTranslator.FromHtml("#1B2430"), Quiet = ColorTranslator.FromHtml("#4F5B69"), Paper = ColorTranslator.FromHtml("#F3F6F8"),
        Side = ColorTranslator.FromHtml("#DDE4EA"), Tape = ColorTranslator.FromHtml("#F5C518"), Red = ColorTranslator.FromHtml("#A3231B");
    static readonly Dictionary<string, string> Steps = new Dictionary<string, string> {
        { "measure", "Step 1 of 4: checking the picture" }, { "speech", "Step 2 of 4: listening to the speech" }, { "look", "Step 3 of 4: looking at the clips" }, { "text", "Step 4 of 4: writing better text for talking videos" } };
    [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint f);

    readonly string root, file; readonly ListBox list = new ListBox();
    readonly Label title = new Label(), note = new Label(), hint = new Label(); readonly ProgressBar bar = new ProgressBar();
    readonly Button go = new Button(), add = new Button(), remove = new Button(), open = new Button();
    Process job; string left = "", step = "", message = "", now = ""; bool stopping; int errors;

    public Footage(string root) {
        this.root = root; file = Path.Combine(root, "queue.txt");
        Text = "Footage index"; Font = new Font("Segoe UI", 10f); BackColor = Paper; ForeColor = Ink; AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(860, 600); MinimumSize = new Size(700, 460); StartPosition = FormStartPosition.CenterScreen; Padding = new Padding(28, 20, 28, 20);
        title.Dock = DockStyle.Top; title.Height = 46; title.Font = new Font("Segoe UI Semibold", 19f); title.UseMnemonic = false;
        note.Dock = DockStyle.Top; note.Height = 50; note.ForeColor = Quiet; note.UseMnemonic = false;
        bar.Dock = DockStyle.Top; bar.Height = 8; bar.Style = ProgressBarStyle.Continuous; bar.AccessibleName = "Progress of this step";
        var gap = new Panel { Dock = DockStyle.Top, Height = 14 };
        list.Dock = DockStyle.Fill; list.BorderStyle = BorderStyle.None; list.BackColor = Color.White; list.DrawMode = DrawMode.OwnerDrawFixed; list.ItemHeight = 54; list.IntegralHeight = false;
        list.SelectionMode = SelectionMode.MultiExtended; list.AccessibleName = "Folders to index"; list.DrawItem += Draw; list.SelectedIndexChanged += delegate { Show_(); };
        list.KeyDown += delegate(object o, KeyEventArgs e) { if (e.KeyCode == Keys.Delete) Remove_(); };
        hint.Dock = DockStyle.Fill; hint.TextAlign = ContentAlignment.MiddleCenter; hint.BackColor = Color.White; hint.ForeColor = Quiet; hint.Text = "Drop folders here, or press Add folder.\nSubfolders are included.";
        var middle = new Panel { Dock = DockStyle.Fill }; middle.Controls.Add(list); middle.Controls.Add(hint);
        var row = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 64, WrapContents = false, Padding = new Padding(0, 16, 0, 0) };
        Plain(add, "Add folder", 130); Plain(remove, "Remove", 110); Plain(open, "Open the folder", 150); Plain(go, "Start", 150);
        go.FlatAppearance.BorderSize = 0; go.Font = new Font("Segoe UI Semibold", 10.5f); row.Controls.AddRange(new Control[] { go, add, remove, open });
        Controls.Add(middle); Controls.Add(gap); Controls.Add(bar); Controls.Add(note); Controls.Add(title); Controls.Add(row);
        AllowDrop = true; DragEnter += delegate(object o, DragEventArgs e) { if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy; };
        DragDrop += delegate(object o, DragEventArgs e) { Add((string[])e.Data.GetData(DataFormats.FileDrop)); };
        add.Click += delegate { using (var d = new FolderBrowserDialog { Description = "Choose a folder with footage. Subfolders are included. The videos are only read.", ShowNewFolderButton = false }) if (d.ShowDialog(this) == DialogResult.OK) Add(new[] { d.SelectedPath }); };
        remove.Click += delegate { Remove_(); }; go.Click += delegate { if (job == null) Start(); else Stop(); };
        open.Click += delegate { var r = Picked().FirstOrDefault(); if (r != null && Directory.Exists(r.Path)) Process.Start("explorer.exe", "\"" + r.Path + "\""); };
        FormClosing += delegate(object o, FormClosingEventArgs e) {
            if (job == null) return;
            if (e.CloseReason == CloseReason.UserClosing && MessageBox.Show(this, "Indexing is still running. Close and stop it? Finished clips are kept.", Text, MessageBoxButtons.YesNo) != DialogResult.Yes) { e.Cancel = true; return; }
            EndJob(); };
        if (File.Exists(file)) foreach (var l in File.ReadAllLines(file)) if (l.Trim() != "") list.Items.Add(new Row { Path = l.Trim() });
        Show_();
    }
    void Plain(Button b, string t, int w) {
        b.Text = t; b.Size = new Size(w, 44); b.Margin = new Padding(0, 0, 12, 0); b.Cursor = Cursors.Hand; b.FlatStyle = FlatStyle.Flat; b.BackColor = Color.White; b.ForeColor = Ink;
        b.FlatAppearance.BorderColor = ColorTranslator.FromHtml("#8995A1"); b.FlatAppearance.MouseOverBackColor = ColorTranslator.FromHtml("#E9EEF2");
    }
    void Draw(object o, DrawItemEventArgs e) {
        if (e.Index < 0) return; var r = (Row)list.Items[e.Index]; bool on = (e.State & DrawItemState.Selected) != 0;
        using (var b = new SolidBrush(on ? Side : Color.White)) e.Graphics.FillRectangle(b, e.Bounds);
        var a = e.Bounds; a.Inflate(-14, -7); var right = a; right.X += a.Width * 6 / 10; right.Width = a.Width * 4 / 10; a.Width = a.Width * 6 / 10 - 12;
        var name = Path.GetFileName(r.Path.TrimEnd('\\', '/')); var f = TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix;
        using (var bold = new Font("Segoe UI Semibold", 10f)) TextRenderer.DrawText(e.Graphics, name == "" ? r.Path : name, bold, a, Ink, f | TextFormatFlags.Top);
        using (var small = new Font("Segoe UI", 8.5f)) TextRenderer.DrawText(e.Graphics, r.Path, small, a, Quiet, TextFormatFlags.PathEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.Bottom);
        TextRenderer.DrawText(e.Graphics, r.State, Font, right, r.Bad ? Red : Ink, f | TextFormatFlags.Right | TextFormatFlags.VerticalCenter);
        if ((e.State & DrawItemState.Focus) != 0) { var x = e.Bounds; x.Inflate(-2, -2); using (var p = new Pen(Ink, 2)) e.Graphics.DrawRectangle(p, x); }
    }

    // ---- the queue
    static string Key(string p) { return p.Replace('\\', '/').TrimEnd('/').ToLowerInvariant(); }
    IEnumerable<Row> Rows { get { return list.Items.Cast<Row>(); } }
    List<Row> Picked() { return list.SelectedItems.Cast<Row>().ToList(); }
    Row Find(string p) { return Rows.FirstOrDefault(r => Key(r.Path) == Key(p)); }
    void Save() { File.WriteAllLines(file, Rows.Select(r => r.Path), new UTF8Encoding(false)); }
    public void Add(string[] paths) {
        message = ""; foreach (var p in paths) { if (!Directory.Exists(p)) { message = "Only folders can be added."; continue; } if (Find(p) == null) list.Items.Add(new Row { Path = p }); }
        Save(); Show_();
    }
    void Remove_() { foreach (var r in Picked()) if (job == null || Key(r.Path) != now) list.Items.Remove(r); Save(); Show_(); }

    // ---- the work
    public void Start() {
        if (job != null || list.Items.Count == 0) return;
        foreach (var r in Rows) { r.State = "Waiting"; r.Bad = false; } message = left = step = now = ""; errors = 0; stopping = false; bar.Value = 0; Save();
        var py = Path.Combine(root, "bin", "python", "python.exe"); Func<string, string> q = s => "\"" + s + "\"";
        var p = new Process { EnableRaisingEvents = true, StartInfo = new ProcessStartInfo(py, "-X utf8 " + q(Path.Combine(root, "job.py")) + " 20000 " + q(py) + " -X utf8 " + q(Path.Combine(root, "indexer.py")) + " run --minutes 19990 --queue " + q(file)) {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = root } };
        string trouble = "";
        p.OutputDataReceived += delegate(object o, DataReceivedEventArgs e) { if (e.Data != null) Ui(delegate { Line(e.Data); }); };
        p.ErrorDataReceived += delegate(object o, DataReceivedEventArgs e) { if (!string.IsNullOrWhiteSpace(e.Data)) trouble = e.Data; };
        p.Exited += delegate { p.WaitForExit(); Ui(delegate { Ended(trouble); }); };
        try { p.Start(); } catch (Exception e) { message = "The indexer could not start: " + e.Message; Show_(); return; }
        job = p; p.BeginOutputReadLine(); p.BeginErrorReadLine(); SetThreadExecutionState(0x80000001); Show_();       // the PC does not fall asleep while it works
    }
    void Ui(Action a) { try { if (IsHandleCreated) BeginInvoke(a); } catch (InvalidOperationException) { } }
    void Line(string l) {
        Match m; Row r;
        if (l.StartsWith("FOLDER ")) { now = Key(l.Substring(7)); r = Find(now); if (r != null) r.State = "Working"; }
        else if ((m = Regex.Match(l, @"^FINISHED (.*) \| (\d+) clips(?:, (\d+) with a problem)?$")).Success) {
            r = Find(m.Groups[1].Value); now = ""; if (r != null) { r.Bad = m.Groups[3].Success; r.State = m.Groups[2].Value == "0" ? "No videos found" : (m.Groups[2].Value == "1" ? "Done, 1 clip" : "Done, " + m.Groups[2].Value + " clips") + (r.Bad ? ", " + m.Groups[3].Value + " failed" : ""); if (r.Bad) errors++; } }
        else if (l.StartsWith("MISSING ")) { r = Find(l.Substring(8)); now = ""; if (r != null) { r.State = "Folder not found"; r.Bad = true; errors++; } }
        else if (l.StartsWith("LEFT ")) left = l.Substring(5);
        else if (l.StartsWith("BUSY")) message = "The indexer is already working on this PC, perhaps started by Claude. Try again later.";
        else if (l == "QUEUE DONE") message = errors > 0 ? "Finished. Look at the red lines below." : "Finished. Each folder now has its index in the subfolder _index.";
        else if ((m = Regex.Match(l, @"^(measure|speech|look|text): (\d+) to do")).Success) { step = m.Groups[2].Value == "0" ? step : Steps[m.Groups[1].Value]; bar.Value = 0; }
        else if ((m = Regex.Match(l, @"^(measure|speech|look|text) (\d+)/(\d+) (.*) \d+s( ERROR.*)?$")).Success) {
            int a = int.Parse(m.Groups[2].Value), b = int.Parse(m.Groups[3].Value); step = Steps[m.Groups[1].Value] + ", clip " + a + " of " + b; bar.Value = Math.Min(100, 100 * a / Math.Max(1, b)); }
        Show_();
    }
    void Ended(string trouble) {
        SetThreadExecutionState(0x80000000); if (job != null) job.Dispose(); job = null;
        foreach (var r in Rows) if (r.State == "Working" || r.State == "Waiting") r.State = "Not finished";
        if (stopping) message = "Stopped. Finished clips are kept, Start goes on from there."; else if (message == "") message = "It stopped by itself. Press Start to go on." + (trouble == "" ? "" : " Last message: " + trouble);
        now = left = step = ""; bar.Value = 0; stopping = false; Show_();
    }
    void Stop() { stopping = true; Show_(); EndJob(); }
    void EndJob() { try { job.StandardInput.Close(); } catch (Exception) { } }                                              // job.py closes everything it started
    static void Set(Control c, string t) { if (c.Text != t) c.Text = t; }
    void Show_() {
        bool busy = job != null; int n = list.Items.Count;
        Set(title, stopping ? "Stopping" : busy ? (left == "" ? "Reading the clips" : "About " + left.Replace(", until about", " left, until about")) : message.StartsWith("Finished") ? "Finished" : n == 0 ? "No folders yet" : n == 1 ? "1 folder in the queue" : n + " folders in the queue");
        Set(note, busy ? (step == "" ? "Looking for new clips." : step + ".") + "\nYou can add more folders meanwhile. Work on this PC makes it slower." : message.StartsWith("Finished. ") ? message.Substring(10) : message != "" ? message : "Clips that are already indexed are skipped. The videos are only read, never changed.");
        go.Text = busy ? "Stop" : "Start"; go.BackColor = busy ? Color.White : n == 0 ? Side : Tape; go.ForeColor = busy ? Red : Ink; go.FlatAppearance.BorderSize = busy ? 1 : 0; go.Enabled = !stopping && n > 0;
        go.FlatAppearance.MouseOverBackColor = busy ? ColorTranslator.FromHtml("#E9EEF2") : ColorTranslator.FromHtml("#FFD630");
        remove.Enabled = Picked().Any(r => !busy || Key(r.Path) != now); open.Enabled = list.SelectedItems.Count == 1; bar.Visible = busy; hint.Visible = n == 0; list.Visible = n > 0; list.Invalidate();
    }

    // ---- test: Footage.exe --test ROOT OUT FOLDER...   clicks through the window with the stand-in indexer.py in ROOT and saves pictures
    static void Test(string root, string outDir, string[] folders) {
        var log = new List<string>(); var f = new Footage(root); f.Show();
        Action<double> wait = s => { var t = DateTime.Now; while ((DateTime.Now - t).TotalSeconds < s) { Application.DoEvents(); System.Threading.Thread.Sleep(10); } };
        Func<Func<bool>, bool> until = c => { for (int i = 0; i < 150 && !c(); i++) wait(.1); return c(); };
        Action<string> snap = n => { wait(.2); using (var b = new Bitmap(f.Width, f.Height)) { f.DrawToBitmap(b, new Rectangle(0, 0, f.Width, f.Height)); b.Save(Path.Combine(outDir, n + ".png")); } };
        Action<string, bool> check = (n, ok) => log.Add((ok ? "ok   " : "FAIL ") + n + (ok ? "" : " | " + f.title.Text + " | " + f.note.Text + " | " + string.Join(", ", f.Rows.Select(r => r.State))));
        check("empty: start is off", !f.go.Enabled && f.hint.Visible); snap("1_empty");
        f.Add(folders.Take(3).ToArray()); f.Add(new[] { folders[0] + "\\", Path.Combine(root, "indexer.py") }); check("same folder only once, files refused", f.list.Items.Count == 3 && f.note.Text.StartsWith("Only folders")); f.message = "";
        f.list.Items.Add(new Row { Path = Path.Combine(root, "gone") }); f.Save(); f.Show_(); snap("2_queue");
        f.go.PerformClick(); check("time left is shown", until(() => f.title.Text.StartsWith("About ") && f.step.Contains(" of "))); snap("3_working");
        f.Add(new[] { folders[3] }); f.list.SelectedIndex = 0; f.remove.PerformClick(); check("the folder in work stays", f.list.Items.Count == 5);
        check("finishes, with the added one", until(() => f.job == null) && f.title.Text == "Finished" && ((Row)f.list.Items[4]).State == "Done, 1 clip"); check("missing folder is red", ((Row)f.list.Items[3]).Bad); snap("4_finished");
        f.list.ClearSelected(); f.list.SelectedIndex = 3; f.remove.PerformClick(); check("remove", f.list.Items.Count == 4 && !File.ReadAllText(f.file).Contains("gone"));
        f.go.PerformClick(); until(() => f.now != ""); int id = f.job.Id; f.go.PerformClick(); check("stop", until(() => f.job == null) && f.note.Text.StartsWith("Stopped")); bool alive = true; try { Process.GetProcessById(id); } catch (ArgumentException) { alive = false; } check("nothing left running", !alive); snap("5_stopped");
        File.WriteAllLines(Path.Combine(outDir, "result.txt"), log); f.Dispose();
    }
    [STAThread] static void Main(string[] a) {
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false); var here = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        if (a.Length > 3 && a[0] == "--test") { try { Test(a[1], a[2], a.Skip(3).ToArray()); } catch (Exception e) { File.WriteAllText(Path.Combine(a[2], "result.txt"), "FAIL " + e); } return; }
        bool first; using (var m = new System.Threading.Mutex(true, "FootageIndexWindow", out first)) { if (first) Application.Run(new Footage(here)); else MessageBox.Show("Footage index is already open.", "Footage index"); }
    }
}
