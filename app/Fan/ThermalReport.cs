using GHelper.UI;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Windows.Forms.DataVisualization.Charting;

namespace GHelper.Fan
{
    /// <summary>
    /// Shows a recorded thermal session: CPU/GPU temperature over time, the applied
    /// PWM duty, and a short summary of peaks and averages.
    ///
    /// The window also drives the recorder itself so a session can be started while
    /// watching the live graph, which is how a fan curve gets tuned: play, watch the
    /// numbers, adjust the curve.
    ///
    /// The layout is built in code instead of a designer file. It is a single column
    /// of stock controls, and building it here keeps the sizes explicit at any DPI.
    /// </summary>
    public class ThermalReport : RForm
    {
        private readonly float _s;

        private RComboBox? _comboSessions;
        private RComboBox? _comboInterval;
        private RChart? _chart;
        private Label? _labelSummary;
        private RButton? _buttonRecord;
        private RButton? _buttonFolder;
        private System.Windows.Forms.Timer? _liveTimer;

        private bool _loading;

        public ThermalReport()
        {
            _s = Math.Max(1f, ControlHelper.GetDpiScale(this).Value);

            AutoScaleMode = AutoScaleMode.None;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            MinimizeBox = false;
            ShowIcon = false;
            StartPosition = FormStartPosition.CenterParent;

            Text = Properties.Strings.ThermalReport;

            BuildLayout();

            InitTheme(false);
            ApplyTheme();

            LoadSessions();
            RefreshReport();

            // A running recording is followed live; the graph is what makes the
            // feedback loop usable, so it refreshes faster than the sample rate.
            _liveTimer = new System.Windows.Forms.Timer { Interval = 2000 };
            _liveTimer.Tick += (_, _) => RefreshReport();
            _liveTimer.Start();

            FormClosed += (_, _) =>
            {
                _liveTimer?.Stop();
                _liveTimer?.Dispose();
            };
        }

        private int Px(int value) => (int)Math.Round(value * _s);

        private void BuildLayout()
        {
            SuspendLayout();

            ClientSize = new Size(Px(760), Px(620));

            int pad = Px(14);
            int width = ClientSize.Width - pad * 2;

            // ---- Session selector + interval ----
            var labelSessions = new Label
            {
                Text = Properties.Strings.ThermalSessions,
                AutoSize = true,
                Location = new Point(pad, pad + Px(6)),
            };

            _comboSessions = new RComboBox
            {
                DropDownStyle = ComboBoxStyle.DropDownList,
                Location = new Point(pad + Px(80), pad),
                Width = width - Px(80) - Px(250),
            };
            _comboSessions.SelectedIndexChanged += (_, _) => { if (!_loading) RefreshReport(); };

            var labelInterval = new Label
            {
                Text = Properties.Strings.ThermalInterval,
                AutoSize = true,
                Location = new Point(pad + width - Px(238), pad + Px(6)),
            };

            _comboInterval = new RComboBox
            {
                DropDownStyle = ComboBoxStyle.DropDownList,
                Location = new Point(pad + width - Px(160), pad),
                Width = Px(160),
            };
            foreach (int seconds in new[] { 1, 2, 5, 10, 30 })
                _comboInterval.Items.Add(seconds + " s");
            _comboInterval.SelectedIndexChanged += (_, _) => ComboInterval_Changed();

            // ---- Chart ----
            _chart = new RChart
            {
                Location = new Point(pad, pad + Px(38)),
                Size = new Size(width, Px(300)),
            };

            var area = new ChartArea("main");
            area.AxisX.Title = "dk";
            area.AxisY.Title = "°C";
            area.AxisX.Minimum = 0;
            area.AxisY.Minimum = 20;
            area.AxisY.Maximum = 105;
            area.AxisX.IntervalAutoMode = IntervalAutoMode.VariableCount;
            _chart.ChartAreas.Add(area);
            _chart.Titles.Add(new Title("CPU / GPU"));

            // ---- Summary ----
            _labelSummary = new Label
            {
                Location = new Point(pad, pad + Px(348)),
                Size = new Size(width, Px(120)),
                AutoSize = false,
            };

            // ---- Buttons ----
            int buttonY = pad + Px(478);
            int buttonHeight = Px(52);

            _buttonRecord = new RButton
            {
                Text = Properties.Strings.ThermalRecord,
                Secondary = true,
                Location = new Point(pad, buttonY),
                Size = new Size(Px(230), buttonHeight),
            };
            _buttonRecord.Click += (_, _) => ToggleRecording();

            _buttonFolder = new RButton
            {
                Text = Properties.Strings.ThermalFolder,
                Secondary = true,
                Location = new Point(pad + Px(240), buttonY),
                Size = new Size(Px(190), buttonHeight),
            };
            _buttonFolder.Click += (_, _) => OpenFolder();

            var buttonClose = new RButton
            {
                Text = Properties.Strings.Close,
                Secondary = true,
                Location = new Point(pad + width - Px(190), buttonY),
                Size = new Size(Px(190), buttonHeight),
            };
            buttonClose.Click += (_, _) => Close();

            Controls.Add(labelSessions);
            Controls.Add(_comboSessions);
            Controls.Add(labelInterval);
            Controls.Add(_comboInterval);
            Controls.Add(_chart);
            Controls.Add(_labelSummary);
            Controls.Add(_buttonRecord);
            Controls.Add(_buttonFolder);
            Controls.Add(buttonClose);

            ResumeLayout(false);
            PerformLayout();
        }

        /// <summary>
        /// RButton gets its colours from ControlHelper on a theme pass, but the pass
        /// runs before these controls exist the first time, so apply them once by hand.
        /// </summary>
        private void ApplyTheme()
        {
            BackColor = RForm.formBack;
            ForeColor = RForm.foreMain;

            foreach (var button in new[] { _buttonRecord, _buttonFolder })
            {
                if (button is null) continue;
                button.BackColor = RForm.buttonSecond;
                button.ForeColor = RForm.foreMain;
                button.FlatStyle = FlatStyle.Flat;
                button.FlatAppearance.BorderColor = RForm.borderSecond;
            }

            _chart?.BackColor = RForm.chartMain;
            if (_chart is not null)
            {
                _chart.ChartAreas[0].BackColor = RForm.chartMain;
                _chart.ChartAreas[0].AxisX.LabelStyle.ForeColor = RForm.foreMain;
                _chart.ChartAreas[0].AxisY.LabelStyle.ForeColor = RForm.foreMain;
                _chart.ChartAreas[0].AxisX.MajorGrid.LineColor = RForm.chartGrid;
                _chart.ChartAreas[0].AxisY.MajorGrid.LineColor = RForm.chartGrid;
                _chart.ChartAreas[0].AxisX.LineColor = RForm.chartGrid;
                _chart.ChartAreas[0].AxisY.LineColor = RForm.chartGrid;
                if (_chart.Titles.Count > 0) _chart.Titles[0].ForeColor = RForm.foreMain;
            }
        }

        private void ComboInterval_Changed()
        {
            if (_loading || _comboInterval is null) return;
            int index = _comboInterval.SelectedIndex;
            if (index < 0) return;

            int[] values = { 1, 2, 5, 10, 30 };
            if (index < values.Length) ThermalLog.IntervalSeconds = values[index];
        }

        public void LoadSessions()
        {
            if (_comboSessions is null) return;

            _loading = true;

            // While recording, the interesting session is the one being written, not
            // whatever was selected before - otherwise stopping a recording would leave
            // the report showing an unrelated old session.
            string? selected = ThermalLog.IsRecording && ThermalLog.CurrentFile.Length > 0
                ? ThermalLog.CurrentFile
                : SelectedFile()?.FullName;

            _comboSessions.Items.Clear();

            foreach (var file in ThermalLog.Sessions())
            {
                string label = file.LastWriteTime.ToString("dd.MM HH:mm")
                               + " · " + Math.Max(1, (int)(file.Length / 40)) + " "
                               + Properties.Strings.ThermalSessions.ToLowerInvariant();

                _comboSessions.Items.Add(new SessionItem(file, label));
            }

            if (_comboSessions.Items.Count == 0)
                _comboSessions.Items.Add(new SessionItem(null, "-"));

            int target = 0;
            if (selected is not null)
            {
                for (int i = 0; i < _comboSessions.Items.Count; i++)
                    if ((_comboSessions.Items[i] as SessionItem)?.File?.FullName == selected)
                        target = i;
            }

            _comboSessions.SelectedIndex = target;

            if (_comboInterval is not null)
            {
                int[] values = { 1, 2, 5, 10, 30 };
                int current = Array.IndexOf(values, ThermalLog.IntervalSeconds);
                _comboInterval.SelectedIndex = current >= 0 ? current : 2;
            }

            _loading = false;
        }

        /// <summary>Re-reads the session list and the graph. Called when the window is reopened.</summary>
        public void Reload()
        {
            LoadSessions();
            RefreshReport();
        }

        private FileInfo? SelectedFile() =>
            (_comboSessions?.SelectedItem as SessionItem)?.File;

        private void ToggleRecording()
        {
            if (ThermalLog.IsRecording)
            {
                ThermalLog.Stop();
            }
            else if (!ThermalLog.Start())
            {
                MessageBox.Show(this, Properties.Strings.ThermalStartFailed,
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            UpdateRecordButton();
            LoadSessions();
            RefreshReport();
        }

        private void UpdateRecordButton()
        {
            if (_buttonRecord is null) return;

            if (ThermalLog.IsRecording)
                _buttonRecord.Text = Properties.Strings.Stop + " · "
                                     + ThermalLog.Elapsed.ToString(@"mm\:ss");
            else
                _buttonRecord.Text = Properties.Strings.ThermalRecord;
        }

        private void OpenFolder()
        {
            try
            {
                Directory.CreateDirectory(ThermalLog.Folder);
                Process.Start(new ProcessStartInfo(ThermalLog.Folder) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                Logger.WriteLine("ThermalReport: can't open folder - " + ex.Message);
            }
        }

        private void RefreshReport()
        {
            if (_chart is null || _labelSummary is null) return;

            UpdateRecordButton();

            // While recording the live file is followed, but only as long as the user has
            // not deliberately picked another session from the list - browsing history
            // during a recording should not be fought by the refresh timer.
            FileInfo? selected = SelectedFile();
            FileInfo? live = ThermalLog.IsRecording && ThermalLog.CurrentFile.Length > 0
                ? new FileInfo(ThermalLog.CurrentFile)
                : null;

            FileInfo? file = live is not null && (selected is null || selected.FullName == live.FullName)
                ? live
                : selected;

            if (file is null || !file.Exists)
            {
                _chart.Series.Clear();
                _labelSummary.Text = "";
                return;
            }

            var rows = ThermalLog.Load(file);
            var samples = rows.Where(r => r.Cpu is not null || r.Gpu is not null).ToList();

            _chart.Series.Clear();

            var cpu = new Series("CPU")
            {
                ChartType = SeriesChartType.Line,
                Color = RForm.colorStandard,
                BorderWidth = 2,
            };

            var gpu = new Series("GPU")
            {
                ChartType = SeriesChartType.Line,
                Color = RForm.colorTurbo,
                BorderWidth = 2,
            };

            int maxMinutes = 1;

            foreach (var row in samples)
            {
                double minutes = row.Elapsed / 60.0;
                maxMinutes = Math.Max(maxMinutes, (int)Math.Ceiling(minutes));

                if (row.Cpu is not null) cpu.Points.AddXY(minutes, row.Cpu.Value);
                if (row.Gpu is not null) gpu.Points.AddXY(minutes, row.Gpu.Value);
            }

            cpu.ChartArea = "main";
            gpu.ChartArea = "main";

            _chart.Series.Add(cpu);
            _chart.Series.Add(gpu);
            _chart.ChartAreas[0].AxisX.Maximum = Math.Max(1, maxMinutes);

            _labelSummary.Text = BuildSummary(samples, rows);
        }

        private string BuildSummary(List<ThermalLog.Row> samples, List<ThermalLog.Row> rows)
        {
            if (samples.Count == 0) return "—";

            List<double> cpuValues = samples.Where(r => r.Cpu is not null).Select(r => r.Cpu!.Value).ToList();
            List<double> gpuValues = samples.Where(r => r.Gpu is not null).Select(r => r.Gpu!.Value).ToList();

            string max = Properties.Strings.ThermalMax;
            string avg = Properties.Strings.ThermalAvg;

            var lines = new List<string>();

            if (cpuValues.Count > 0)
                lines.Add($"CPU   {max} {cpuValues.Max():0}°C   {avg} {cpuValues.Average():0}°C"
                          + $"   >90°C %{Percent(cpuValues, 90):0}");

            if (gpuValues.Count > 0)
                lines.Add($"GPU   {max} {gpuValues.Max():0}°C   {avg} {gpuValues.Average():0}°C"
                          + $"   >85°C %{Percent(gpuValues, 85):0}");

            int maxRpm = Math.Max(samples.Max(r => r.CpuRpm), samples.Max(r => r.GpuRpm));
            int maxPwm = samples.Max(r => r.Pwm);

            if (maxRpm > 0) lines.Add($"Fan   {max} {maxRpm} RPM");
            if (maxPwm > 0) lines.Add($"PWM   {max} {maxPwm}/200  (%{maxPwm * 100 / 200})");

            int seconds = rows.Count > 0 ? rows.Max(r => r.Elapsed) : 0;
            lines.Add($"{Properties.Strings.ThermalDuration}  {TimeSpan.FromSeconds(seconds):mm\\:ss}"
                      + $"   {Properties.Strings.ThermalSamples} {samples.Count}");

            var events = rows.Where(r => r.Event.Length > 0).ToList();
            if (events.Count > 0)
                lines.Add(Properties.Strings.ThermalEvents + "  "
                          + string.Join(", ", events.Take(4).Select(e => e.Time.ToString("HH:mm") + " " + e.Event)));

            return string.Join("\n", lines);
        }

        private static double Percent(List<double> values, double threshold)
        {
            if (values.Count == 0) return 0;
            return values.Count(v => v > threshold) * 100.0 / values.Count;
        }

        /// <summary>Combo box entry. A null file renders the "no sessions" placeholder.</summary>
        private class SessionItem
        {
            public FileInfo? File { get; }
            private readonly string _label;

            public SessionItem(FileInfo? file, string label)
            {
                File = file;
                _label = label;
            }

            public override string ToString() => _label;
        }
    }
}
