"""IATRADING: agente local de investigación cuantitativa y backtesting walk-forward.

Creado por Dario Alejandro Vasquez Vega. Contacto: hypestwave@gmail.com.
"""
from __future__ import annotations

import os
import json
import queue
import tempfile
import subprocess
import sys
import threading
import time
import csv
import re
from collections import Counter
from collections import deque
from datetime import datetime, timedelta
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.error import URLError
from urllib.request import urlopen


BASE = Path(__file__).resolve().parent
AGENTE = BASE / "agente_iatrading.py"
ENV_FILE = BASE / "config" / ".env"
STATE_FILE = BASE / "memoria" / "estado.json"
OLLAMA_TAGS = "http://localhost:11434/api/tags"
MODELO = "qwen2.5:3b"
CREADOR = "Dario Alejandro Vasquez Vega"
EMAIL_CONTACTO = "hypestwave@gmail.com"
COLORES = {
    "fondo": "#10151d", "panel": "#171f2a", "panel2": "#1c2734",
    "borde": "#2b3949", "texto": "#edf3fa", "suave": "#95a6b8",
    "acento": "#59c7b5", "azul": "#78a9ff", "verde": "#59d69b",
    "ambar": "#f0bd66", "rojo": "#ff7777",
}


def leer_env() -> dict[str, str]:
    valores: dict[str, str] = {}
    if not ENV_FILE.exists():
        return valores
    try:
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                valores[key.strip()] = value.strip().strip("\"'")
    except OSError:
        pass
    return valores


def guardar_hilos_env(threads: int, logical: int, archivo: Path = ENV_FILE):
    """Persiste el modo de CPU sin alterar credenciales u otras opciones del .env."""
    if not 1 <= threads <= logical:
        raise ValueError(f"El número de hilos debe estar entre 1 y {logical}.")
    lines = archivo.read_text(encoding="utf-8-sig").splitlines() if archivo.exists() else []
    updates = {"IATRADING_CPU_THREADS": str(threads),
               "IATRADING_CPU_FRACTION": f"{threads / logical:.6f}",
               "IATRADING_GPU_LAYERS": "-1"}
    found = set()
    output = []
    for line in lines:
        stripped = line.strip()
        key = stripped.split("=", 1)[0] if "=" in stripped and not stripped.startswith("#") else None
        if key in updates:
            if key not in found:
                output.append(f"{key}={updates[key]}")
                found.add(key)
        else:
            output.append(line)
    for key, value in updates.items():
        if key not in found:
            output.append(f"{key}={value}")
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=archivo.parent,
                                         prefix=f"{archivo.name}.", suffix=".tmp", delete=False) as f:
            temp_name = f.name
            f.write("\n".join(output).rstrip() + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, archivo)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


class IATradingUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("IATRADING · Centro de operaciones")
        self.geometry("1450x1180")
        self.minsize(1100, 900)
        self.configure(bg=COLORES["fondo"])
        self.process: subprocess.Popen | None = None
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self.ollama_ok = False
        self.model_found = False
        self.iteration = 0
        self.last_action = "Esperando el primer ciclo"
        self.agent_state = "Detenido"
        self.stop_requested = False
        self.auto_start_pending = True
        self.shutdown_dialog = None
        self.shutdown_after_id = None
        self.shutdown_seconds = 30
        self.shutdown_command_issued = False
        self.restart_history = deque()
        self.offline_checks = 0
        self.restart_check_after_id = None
        self.env = leer_env()
        self._styles()
        self._build()
        self._load_saved_progress()
        self._load_saved_activity()
        self._refresh_sources()
        self._check_ollama()
        self.after(150, self._drain_events)
        self.after(8000, self._periodic_health)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind_all("<Escape>", self._cancel_shutdown)

    def _styles(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TFrame", background=COLORES["fondo"])
        s.configure("Panel.TFrame", background=COLORES["panel"])
        s.configure("TLabel", background=COLORES["fondo"], foreground=COLORES["texto"], font=("Segoe UI", 10))
        s.configure("Muted.TLabel", background=COLORES["panel"], foreground=COLORES["suave"], font=("Segoe UI", 9))
        s.configure("PanelTitle.TLabel", background=COLORES["panel"], foreground=COLORES["texto"], font=("Segoe UI Semibold", 11))
        s.configure("Value.TLabel", background=COLORES["panel"], foreground=COLORES["texto"], font=("Segoe UI Semibold", 17))
        s.configure("Hero.TLabel", background=COLORES["fondo"], foreground=COLORES["texto"], font=("Segoe UI Semibold", 24))
        s.configure("Sub.TLabel", background=COLORES["fondo"], foreground=COLORES["suave"], font=("Segoe UI", 10))
        s.configure("Accent.TButton", background=COLORES["acento"], foreground="#0b1718", padding=(17, 9), font=("Segoe UI Semibold", 10), borderwidth=0)
        s.map("Accent.TButton", background=[("active", "#76dfcd"), ("disabled", "#35434b")])
        s.configure("Stop.TButton", background="#35404d", foreground=COLORES["texto"], padding=(15, 9), font=("Segoe UI Semibold", 10), borderwidth=0)
        s.map("Stop.TButton", background=[("active", "#485768"), ("disabled", "#252f3a")])

    def _build(self):
        outer = ttk.Frame(self, padding=(22, 12, 22, 9))
        outer.pack(fill="both", expand=True)
        head = ttk.Frame(outer)
        head.pack(fill="x", pady=(0, 8))
        title_box = ttk.Frame(head)
        title_box.pack(side="left", fill="x", expand=True)
        ttk.Label(title_box, text="IATRADING", style="Hero.TLabel").pack(anchor="w")
        ttk.Label(title_box, text=f"Investigación walk-forward · Creado por {CREADOR} · {EMAIL_CONTACTO}", style="Sub.TLabel").pack(anchor="w", pady=(2, 0))
        self.start_btn = ttk.Button(head, text="▶  Iniciar agente", style="Accent.TButton", command=self.start_agent)
        self.start_btn.pack(side="right", padx=(8, 0), pady=4)
        self.stop_btn = ttk.Button(head, text="■  Detener", style="Stop.TButton", command=self.stop_agent, state="disabled")
        self.stop_btn.pack(side="right", pady=4)
        self.report_btn = ttk.Button(head, text="▤  Informe de activo", style="Stop.TButton",
                                     command=self._open_report_dialog)
        self.report_btn.pack(side="right", padx=(0, 8), pady=4)

        self.banner = tk.Frame(outer, bg=COLORES["panel"], highlightbackground=COLORES["borde"], highlightthickness=1)
        self.banner.pack(fill="x", pady=(0, 8))
        self.agent_dot = tk.Label(self.banner, text="●", bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 16))
        self.agent_dot.pack(side="left", padx=(12, 8), pady=7)
        self.status_var = tk.StringVar(value="Agente detenido")
        tk.Label(self.banner, textvariable=self.status_var, bg=COLORES["panel"], fg=COLORES["texto"], font=("Segoe UI Semibold", 10)).pack(side="left", pady=8)
        self.health_var = tk.StringVar(value="Comprobando conexión con Ollama…")
        tk.Label(self.banner, textvariable=self.health_var, bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 9)).pack(side="right", padx=15)

        cards = ttk.Frame(outer)
        cards.pack(fill="x", pady=(0, 8))
        self.metric_cards = cards
        self.iter_value = self._metric(cards, "ITERACIÓN", "—", "Último ciclo registrado")
        self.action_value = self._metric(cards, "ACTIVIDAD", "En espera", "Acción reportada por el agente")
        logical = os.cpu_count() or 1
        try:
            threads = int(self.env.get("IATRADING_CPU_THREADS", "0"))
        except ValueError:
            threads = 0
        if threads < 1:
            try:
                fraction = min(1.0, max(0.01, float(self.env.get("IATRADING_CPU_FRACTION", "0.5"))))
            except ValueError:
                fraction = 0.5
            threads = max(1, int(logical * fraction))
        threads = min(logical, threads)
        self.resources_value = self._metric(cards, "RECURSOS DE INFERENCIA", f"{threads} / {logical} hilos CPU", "GPU: máximo automático disponible")
        self.iter_value.master.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.action_value.master.pack(side="left", fill="both", expand=True, padx=4)
        self.resources_value.master.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.resource_panel = self._build_resource_controls(outer, logical)
        self.resource_panel.pack_forget()
        self.metric_cards.pack_forget()

        mid = ttk.Frame(outer)
        mid.pack(fill="x", pady=(0, 8))
        source_panel = self._panel(mid, "Fuentes de datos", "Claves configuradas localmente; su presencia no prueba que el proveedor responda.")
        source_panel.pack(side="left", fill="both", expand=True, padx=(0, 7))
        self.source_rows = ttk.Frame(source_panel, style="Panel.TFrame", padding=(12, 2, 12, 5))
        self.source_rows.pack(fill="x")
        self.sources: dict[str, tk.Label] = {}
        for i, name in enumerate(("yfinance", "FRED", "Alpha Vantage", "Finnhub", "Alpaca paper")):
            row = tk.Frame(self.source_rows, bg=COLORES["panel"])
            row.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 6), pady=2)
            tk.Label(row, text=name, bg=COLORES["panel"], fg=COLORES["texto"], font=("Segoe UI", 9)).pack(side="left")
            badge = tk.Label(row, text="●", bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 9))
            badge.pack(side="right")
            self.sources[name] = badge
        self.source_rows.columnconfigure(0, weight=1)
        self.source_rows.columnconfigure(1, weight=1)
        self.source_rows.pack_forget()

        op_panel = self._panel(mid, "Estado operativo", "Lecturas del servicio local y del proceso.")
        op_panel.pack(side="left", fill="both", expand=True, padx=(7, 0))
        op_rows = tk.Frame(op_panel, bg=COLORES["panel"], padx=10, pady=2)
        op_rows.pack(fill="x")
        self.ollama_value = self._panel_value(op_rows, "Servicio Ollama", "Comprobando…", 0, 0)
        self.model_value = self._panel_value(op_rows, "Modelo qwen2.5:3b", "Comprobando disponibilidad…", 0, 1)
        self.gpu_value = self._panel_value(op_rows, "Aceleración", "Consultando ollama ps…", 1, 0)
        self.disk_value = self._panel_value(op_rows, "Espacio local", "Límite: 2 GB", 1, 1)
        self.cpu_value = self._panel_value(op_rows, "CPU", "— %", 2, 0)
        self.memory_value = self._panel_value(op_rows, "Memoria", "— GB", 2, 1)
        self.network_value = self._panel_value(op_rows, "Red", "Comprobando…", 3, 0)
        self.process_value = self._panel_value(op_rows, "Agente", "Detenido", 3, 1)
        self.operational_rows = op_rows
        self.operational_rows.pack_forget()

        toggles = ttk.Frame(outer)
        toggles.pack(fill="x", pady=(0, 7))
        self.resources_toggle = ttk.Button(toggles, text="＋ Recursos y límites", style="Stop.TButton",
                                           command=self._toggle_resources)
        self.resources_toggle.pack(side="left", padx=(0, 7))
        self.state_toggle = ttk.Button(toggles, text="＋ Estado operativo detallado", style="Stop.TButton",
                                       command=self._toggle_operational)
        self.state_toggle.pack(side="left")
        self.sources_toggle = ttk.Button(toggles, text="＋ Fuentes", style="Stop.TButton",
                                         command=self._toggle_sources)
        self.sources_toggle.pack(side="left", padx=(7, 0))
        self.metrics_toggle = ttk.Button(toggles, text="＋ Resumen y recursos", style="Stop.TButton",
                                         command=self._toggle_metrics)
        self.metrics_toggle.pack(side="left", padx=(7, 0))

        analytics = tk.Frame(outer, bg=COLORES["panel"], highlightbackground=COLORES["borde"], highlightthickness=1)
        self.analytics_panel = analytics
        analytics.pack(fill="x", pady=(0, 8))
        analytics_head = tk.Frame(analytics, bg=COLORES["panel"])
        analytics_head.pack(fill="x", padx=12, pady=(7, 3))
        tk.Label(analytics_head, text="Actividad y datos procesados", bg=COLORES["panel"], fg=COLORES["texto"],
                 font=("Segoe UI Semibold", 11)).pack(side="left")
        self.chart_period = tk.StringVar(value="Día")
        period_box = ttk.Combobox(analytics_head, textvariable=self.chart_period, values=("Día", "Hora", "Mes"),
                                  width=8, state="readonly")
        period_box.pack(side="right")
        period_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_activity_chart())
        self.activity_summary = tk.Label(analytics, text="Cargando resumen…", bg=COLORES["panel"],
                                         fg=COLORES["suave"], font=("Segoe UI", 9), justify="left", anchor="w")
        self.activity_summary.pack(fill="x", padx=14, pady=(0, 3))
        self.result_summary = tk.Label(analytics, text="Último resultado: sin datos", bg=COLORES["panel"],
                                       fg=COLORES["texto"], font=("Segoe UI Semibold", 9), justify="left", anchor="w")
        self.result_summary.pack(fill="x", padx=14, pady=(0, 3))
        self.chart_units = tk.Label(analytics, text="Eje X: periodo · Eje Y: ciclos (informes conservados)",
                                    bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 8), anchor="w")
        self.chart_units.pack(fill="x", padx=14, pady=(0, 2))
        self.activity_chart = tk.Canvas(analytics, height=150, bg="#0d131a", highlightthickness=0)
        self.activity_chart.pack(fill="x", padx=12, pady=(0, 10))
        self.activity_chart.bind("<Configure>", lambda _event: self._draw_activity_chart())
        self._refresh_activity_chart()
        # El gráfico queda visible al abrir; los datos técnicos secundarios siguen plegados.
        self.chart_toggle = ttk.Button(toggles, text="− Actividad y datos", style="Stop.TButton",
                                       command=self._toggle_chart)
        self.chart_toggle.pack(side="left", padx=(7, 0))

        log_panel = self._panel(outer, "Registro de actividad", "Mensajes en vivo: inicio, acciones, resultados y errores.")
        self._log_panel = log_panel
        log_panel.pack(fill="both", expand=True)
        log_wrap = tk.Frame(log_panel, bg=COLORES["panel"], padx=14, pady=0)
        log_wrap.pack(fill="both", expand=True, pady=(0, 14))
        self.log = tk.Text(log_wrap, bg="#0d131a", fg="#c7d5e4", insertbackground="white", relief="flat",
                           font=("Cascadia Code", 10), wrap="word", padx=12, pady=8, height=52, state="disabled")
        scroll = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.log.tag_configure("error", foreground=COLORES["rojo"])
        self.log.tag_configure("action", foreground=COLORES["acento"])
        self.log.tag_configure("info", foreground=COLORES["azul"])

        foot = ttk.Frame(outer)
        foot.pack(fill="x", pady=(7, 0))
        ttk.Label(foot, text=f"Creado por {CREADOR} · {EMAIL_CONTACTO}  |  Solo backtesting/paper; no envía órdenes reales.", style="Sub.TLabel").pack(side="left")
        ttk.Button(foot, text="Abrir carpeta", style="Stop.TButton", command=self.open_folder).pack(side="right")

    def _toggle_resources(self):
        if self.resource_panel.winfo_manager():
            self.resource_panel.pack_forget()
            self.resources_toggle.configure(text="＋ Recursos y límites")
        else:
            self.resource_panel.pack(fill="x", pady=(0, 14), before=self._log_panel)
            self.resources_toggle.configure(text="− Recursos y límites")

    def _toggle_operational(self):
        if self.operational_rows.winfo_manager():
            self.operational_rows.pack_forget()
            self.state_toggle.configure(text="＋ Estado operativo detallado")
        else:
            self.operational_rows.pack(fill="x")
            self.state_toggle.configure(text="− Estado operativo detallado")

    def _toggle_sources(self):
        if self.source_rows.winfo_manager():
            self.source_rows.pack_forget()
            self.sources_toggle.configure(text="＋ Fuentes")
        else:
            self.source_rows.pack(fill="x")
            self.sources_toggle.configure(text="− Fuentes")

    def _toggle_metrics(self):
        if self.metric_cards.winfo_manager():
            self.metric_cards.pack_forget()
            self.metrics_toggle.configure(text="＋ Resumen y recursos")
            if self.resource_panel.winfo_manager():
                self.resource_panel.pack_forget()
                self.resources_toggle.configure(text="＋ Recursos y límites")
        else:
            self.metric_cards.pack(fill="x", pady=(0, 8), before=self._log_panel)
            self.resource_panel.pack(fill="x", pady=(0, 8), before=self._log_panel)
            self.metrics_toggle.configure(text="− Resumen y recursos")
            self.resources_toggle.configure(text="− Recursos y límites")

    def _toggle_chart(self):
        if self.analytics_panel.winfo_manager():
            self.analytics_panel.pack_forget()
            self.chart_toggle.configure(text="＋ Actividad y datos")
        else:
            self.analytics_panel.pack(fill="x", pady=(0, 8), before=self._log_panel)
            self.chart_toggle.configure(text="− Actividad y datos")

    def _activity_data(self):
        reports = sorted(BASE.glob("informes/informe_*.md"), key=lambda p: p.stat().st_mtime)
        timestamps = [datetime.fromtimestamp(p.stat().st_mtime) for p in reports]
        prices_path = BASE / "datos" / "precios.csv"
        sessions = assets = cells = 0
        if prices_path.exists():
            try:
                with prices_path.open("r", encoding="utf-8-sig", newline="") as stream:
                    reader = csv.reader(stream)
                    header = next(reader, [])
                    assets = max(0, len(header) - 1)
                    for row in reader:
                        if row:
                            sessions += 1
                            cells += sum(1 for value in row[1:] if value.strip())
            except (OSError, UnicodeError, csv.Error):
                pass
        experiment_path = BASE / "datos" / "experimentos.csv"
        experiments = 0
        try:
            with experiment_path.open("r", encoding="utf-8-sig", newline="") as stream:
                experiments = max(0, sum(1 for _ in csv.DictReader(stream)))
        except (OSError, UnicodeError, csv.Error):
            pass
        return timestamps, sessions, assets, cells, experiments

    def _refresh_activity_chart(self):
        timestamps, sessions, assets, cells, experiments = self._activity_data()
        self.activity_summary.configure(
            text=(f"Informes conservados: {len(timestamps)} ciclos · Precios: {sessions:,} jornadas × {assets} activos "
                  f"({cells:,} observaciones con dato) · Experimentos guardados: {experiments:,}. "
                  "Los ciclos reflejan los informes que conserva la poda actual.").replace(",", "."))
        self.chart_units.configure(text={
            "Día": "Eje X: fecha (últimos 14 días) · Eje Y: ciclos/día (informes conservados)",
            "Hora": "Eje X: hora local (00–23) · Eje Y: ciclos/hora (informes conservados)",
            "Mes": "Eje X: mes (últimos 12) · Eje Y: ciclos/mes (informes conservados)",
        }.get(self.chart_period.get(), "Eje X: periodo · Eje Y: ciclos"))
        self._refresh_result_summary()
        self._draw_activity_chart(timestamps)

    def _refresh_result_summary(self):
        path = BASE / "datos" / "experimentos.csv"
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if not rows:
                self.result_summary.configure(text="Último resultado: todavía no hay experimentos registrados.")
                return
            item = rows[-1]
            strategy = float(item.get("sharpe_test") or 0)
            benchmark = float(item.get("sharpe_bh_test") or 0)
            verdict = "por encima" if strategy > benchmark else "por debajo o igual a"
            self.result_summary.configure(text=(
                f"Último experimento: {item.get('accion','?')} · {item.get('ticker','?')} · "
                f"Sharpe OOS {strategy:.3f} {verdict} benchmark {benchmark:.3f} · "
                f"{item.get('cambios_test','?')} cambios · costes comisión {item.get('comision','?')} + "
                f"slippage {item.get('slippage','?')}. Exploratorio; no es señal de inversión."))
        except (OSError, ValueError, csv.Error):
            self.result_summary.configure(text="Último resultado: CSV de experimentos no disponible o ilegible.")

    def _open_report_dialog(self):
        dialog = tk.Toplevel(self)
        dialog.title("Informe de resultados por activo")
        dialog.configure(bg=COLORES["panel"])
        dialog.resizable(False, False)
        dialog.transient(self)
        box = tk.Frame(dialog, bg=COLORES["panel"], padx=18, pady=16)
        box.pack(fill="both", expand=True)
        tk.Label(box, text="Generar informe de investigación", bg=COLORES["panel"], fg=COLORES["texto"],
                 font=("Segoe UI Semibold", 12)).pack(anchor="w", pady=(0, 10))
        tk.Label(box, text="Activo / ticker", bg=COLORES["panel"], fg=COLORES["suave"]).pack(anchor="w")
        ticker_var = tk.StringVar(value="SPY")
        ticker_entry = ttk.Entry(box, textvariable=ticker_var, width=24)
        ticker_entry.pack(anchor="w", pady=(3, 9))
        tk.Label(box, text="Mercado / contexto (descriptivo)", bg=COLORES["panel"], fg=COLORES["suave"]).pack(anchor="w")
        market_var = tk.StringVar(value="ETF / mercado estadounidense")
        ttk.Entry(box, textvariable=market_var, width=42).pack(anchor="w", pady=(3, 12))
        ttk.Button(box, text="Generar Markdown", style="Accent.TButton",
                   command=lambda: self._generate_asset_report(ticker_var.get(), market_var.get(), dialog)).pack(anchor="w")

    def _generate_asset_report(self, ticker, market, dialog):
        ticker = ticker.strip().upper()
        market = market.strip() or "No especificado"
        if not ticker or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-^=" for ch in ticker):
            messagebox.showerror("Ticker no válido", "Escribe un ticker simple, por ejemplo SPY o BTC-USD.", parent=dialog)
            return
        path = BASE / "datos" / "experimentos.csv"
        rows = []
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = [r for r in csv.DictReader(stream) if r.get("ticker", "").upper() == ticker]
        except (OSError, csv.Error, UnicodeError):
            pass
        prices_path = BASE / "datos" / "precios.csv"
        price_info = "Sin serie de precios local para este ticker."
        if prices_path.exists():
            try:
                with prices_path.open("r", encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    rows_px = [r for r in reader if ticker in r and (r.get(ticker) or "").strip()]
                if rows_px:
                    first, last = rows_px[0], rows_px[-1]
                    price_info = (f"Observaciones diarias disponibles: {len(rows_px)}. "
                                  f"Rango local: {next(iter(first.values()))} a {next(iter(last.values()))}.")
            except (OSError, csv.Error, UnicodeError):
                pass
        lines = [f"# Informe de investigación: {ticker}", "", f"**Mercado/contexto:** {market}",
                 f"**Generado:** {datetime.now():%Y-%m-%d %H:%M}", "", "## Cobertura de datos", price_info,
                 "", "## Backtests guardados"]
        if not rows:
            lines += ["No hay backtests guardados para este activo. No se generan proyecciones numéricas."]
        else:
            lines.append(f"Experimentos encontrados: {len(rows)}. Las métricas siguientes son retrospectivas y exploratorias.")
            lines.append("")
            lines.append("| Fecha | Técnica | Parámetros | Sharpe OOS | Sharpe benchmark | CAGR OOS | Drawdown máx. | Cambios |")
            lines.append("|---|---|---|---:|---:|---:|---:|---:|")
            for r in rows[-20:]:
                lines.append(f"| {r.get('fecha','')} | {r.get('accion','')} | {r.get('params','')} | {r.get('sharpe_test','')} | {r.get('sharpe_bh_test','')} | {r.get('ret_anual_test','')} | {r.get('max_dd_test','')} | {r.get('cambios_test','')} |")
            try:
                latest = rows[-1]
                cagr = float(latest.get("ret_anual_test", ""))
                vol = float(latest.get("vol_test", "")) if latest.get("vol_test") else None
                lines += ["", "## Escenarios matemáticos hipotéticos", ""
                          "No son pronósticos ni recomendaciones. Son ejemplos de capitalización a 1, 3 y 5 años "
                          "usando el CAGR histórico del último backtest como supuesto constante; ignoran cambios de régimen, "
                          "impuestos, liquidez y riesgo de pérdida. El CAGR pasado no estima de forma fiable el retorno futuro.", "",
                          f"Supuesto histórico usado: CAGR OOS = {cagr:.2%}.", "", "| Horizonte | Factor hipotético sobre capital inicial |", "|---:|---:|"]
                for years in (1, 3, 5):
                    factor = (1 + cagr) ** years if 1 + cagr > 0 else 0
                    lines.append(f"| {years} año{'s' if years != 1 else ''} | {factor:.3f}× |")
                if vol is not None:
                    lines.append(f"Volatilidad anualizada registrada: {vol:.2%}.")
            except (ValueError, TypeError):
                lines += ["", "## Escenarios", "No hay CAGR OOS numérico válido; no se generan escenarios."]
        lines += ["", "## Lectura y límites", ""
                  "El backtest compara ventanas históricas fuera de muestra y no valida una estrategia para operar dinero real. "
                  "Comprueba consistencia por ventana, benchmark, costes, actividad, datos intactos y paper trading antes de cualquier decisión."]
        folder = BASE / "informes"
        folder.mkdir(exist_ok=True)
        output = folder / f"informe_activo_{ticker}_{datetime.now():%Y%m%d_%H%M%S}.md"
        output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._append_log(f"Informe de investigación generado: {output.name}")
        dialog.destroy()
        try:
            os.startfile(str(output))
        except (AttributeError, OSError):
            messagebox.showinfo("Informe generado", f"Guardado en {output}")

    def _refresh_machine_stats(self):
        if not self.winfo_exists():
            return
        threading.Thread(target=self._read_machine_stats, daemon=True).start()
        self.after(10000, self._refresh_machine_stats)

    def _read_machine_stats(self):
        script = ("$cpu=(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average; "
                  "$os=Get-CimInstance Win32_OperatingSystem; "
                  "$used=($os.TotalVisibleMemorySize-$os.FreePhysicalMemory)/1MB; "
                  "$total=$os.TotalVisibleMemorySize/1MB; "
                  "[pscustomobject]@{cpu=[math]::Round($cpu,1);used=[math]::Round($used,2);total=[math]::Round($total,2)}|ConvertTo-Json -Compress")
        try:
            r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], capture_output=True,
                               text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(r.stdout)
            self.events.put(("machine", json.dumps(data)))
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            self.events.put(("machine", "{}"))

    def _draw_activity_chart(self, timestamps=None):
        if not hasattr(self, "activity_chart"):
            return
        if timestamps is None:
            timestamps = self._activity_data()[0]
        canvas = self.activity_chart
        canvas.delete("all")
        width = max(500, canvas.winfo_width())
        height = max(130, canvas.winfo_height())
        period = self.chart_period.get() if hasattr(self, "chart_period") else "Día"
        now = datetime.now()
        if period == "Hora":
            labels = [f"{h:02d}" for h in range(24)]
            counts = Counter(t.hour for t in timestamps)
        elif period == "Mes":
            labels = [(now.replace(day=1) - timedelta(days=31 * i)).strftime("%Y-%m") for i in range(11, -1, -1)]
            keys = [now.replace(day=1) - timedelta(days=31 * i) for i in range(11, -1, -1)]
            labels = [d.strftime("%b %y") for d in keys]
            counts = Counter((t.year, t.month) for t in timestamps)
            values = [counts[(d.year, d.month)] for d in keys]
            return self._draw_bars(labels, values, width, height, step=max(1, len(labels) // 6))
        else:
            labels = [(now.date() - timedelta(days=i)).strftime("%d/%m") for i in range(13, -1, -1)]
            dates = [now.date() - timedelta(days=i) for i in range(13, -1, -1)]
            counts = Counter(t.date() for t in timestamps)
            values = [counts[d] for d in dates]
            return self._draw_bars(labels, values, width, height, step=2)
        return self._draw_bars(labels, [counts[i] for i in range(24)], width, height, step=3)

    def _draw_bars(self, labels, values, width, height, step):
        canvas = self.activity_chart
        left, right, top, bottom = 28, width - 16, 12, height - 28
        canvas.create_line(left, bottom, right, bottom, fill=COLORES["borde"])
        max_value = max(values, default=0) or 1
        slot = max(8, (right - left) / max(1, len(values)))
        for i, value in enumerate(values):
            x0 = left + i * slot + 3
            x1 = left + (i + 1) * slot - 3
            bar_height = (bottom - top) * value / max_value
            if value:
                canvas.create_rectangle(x0, bottom - bar_height, x1, bottom, fill=COLORES["acento"], outline="")
                canvas.create_text((x0 + x1) / 2, bottom - bar_height - 8, text=str(value), fill=COLORES["texto"], font=("Segoe UI", 8))
            if i % step == 0:
                canvas.create_text((x0 + x1) / 2, bottom + 13, text=labels[i], fill=COLORES["suave"], font=("Segoe UI", 8))

    def _metric(self, parent, title, value, note):
        card = tk.Frame(parent, bg=COLORES["panel"], highlightbackground=COLORES["borde"], highlightthickness=1, padx=12, pady=7)
        tk.Label(card, text=title, bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI Semibold", 8)).pack(anchor="w")
        value_label = tk.Label(card, text=value, bg=COLORES["panel"], fg=COLORES["texto"], font=("Segoe UI Semibold", 14))
        value_label.pack(anchor="w", pady=(4, 1))
        tk.Label(card, text=note, bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 8)).pack(anchor="w")
        return value_label

    def _panel(self, parent, title, note):
        panel = tk.Frame(parent, bg=COLORES["panel"], highlightbackground=COLORES["borde"], highlightthickness=1)
        tk.Label(panel, text=title, bg=COLORES["panel"], fg=COLORES["texto"], font=("Segoe UI Semibold", 10)).pack(anchor="w", padx=12, pady=(7, 1))
        tk.Label(panel, text=note, bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 8), wraplength=900, justify="left").pack(anchor="w", padx=12, pady=(0, 3))
        return panel

    def _panel_value(self, parent, name, value, row_index, column_index):
        cell = tk.Frame(parent, bg=COLORES["panel"], padx=4, pady=4)
        cell.grid(row=row_index, column=column_index, sticky="ew")
        tk.Label(cell, text=name, bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 8)).pack(side="left")
        label = tk.Label(cell, text=value, bg=COLORES["panel"], fg=COLORES["texto"], font=("Segoe UI Semibold", 8))
        label.pack(side="right")
        parent.columnconfigure(column_index, weight=1)
        return label

    def _build_resource_controls(self, parent, logical):
        panel = self._panel(parent, "Modo de trabajo y recursos",
                            "El cambio se guarda en config/.env y se aplica a la siguiente petición de Ollama. No limita otras apps del PC.")
        row = tk.Frame(panel, bg=COLORES["panel"], padx=14, pady=8)
        row.pack(fill="x")
        pc_threads = min(2, logical)
        self.mode_buttons = {}
        pc_button = ttk.Button(row, text=f"PC en uso · {pc_threads} hilos", style="Stop.TButton",
                                command=lambda: self._apply_threads(pc_threads))
        pc_button.pack(side="left", padx=(0, 7))
        self.mode_buttons[pc_threads] = pc_button
        full_button = ttk.Button(row, text=f"Toda potencia · {logical} hilos", style="Stop.TButton",
                                  command=lambda: self._apply_threads(logical))
        full_button.pack(side="left", padx=(0, 7))
        self.mode_buttons[logical] = full_button
        try:
            current = int(self.env.get("IATRADING_CPU_THREADS", str(min(2, logical))))
        except ValueError:
            current = min(2, logical)
        for value, button in self.mode_buttons.items():
            button.configure(style="Accent.TButton" if value == current else "Stop.TButton")
        tk.Label(row, text="Hilos manuales", bg=COLORES["panel"], fg=COLORES["suave"],
                 font=("Segoe UI", 9)).pack(side="left", padx=(16, 6))
        self.thread_entry_var = tk.StringVar(value=self.env.get("IATRADING_CPU_THREADS", str(min(2, logical))))
        self.thread_entry = ttk.Entry(row, textvariable=self.thread_entry_var, width=6, justify="center")
        self.thread_entry.pack(side="left", ipady=4)
        ttk.Button(row, text="Aplicar", style="Accent.TButton", command=self._apply_manual_threads).pack(side="left", padx=8)
        self.resource_note = tk.Label(row, text=f"Rango: 1–{logical}; GPU en máximo automático (-1).",
                                      bg=COLORES["panel"], fg=COLORES["suave"], font=("Segoe UI", 8))
        self.resource_note.pack(side="left", padx=8)
        return panel

    def _apply_manual_threads(self):
        value = self.thread_entry_var.get().strip()
        if not value.isdigit():
            messagebox.showerror("Hilos no válidos", "Escribe un número entero de hilos.")
            return
        self._apply_threads(int(value))

    def _apply_threads(self, threads: int):
        logical = os.cpu_count() or 1
        if not 1 <= threads <= logical:
            messagebox.showerror("Fuera de rango", f"Este equipo informa {logical} procesadores lógicos. Elige entre 1 y {logical} hilos.")
            return
        try:
            guardar_hilos_env(threads, logical)
            self.env = leer_env()
            self._refresh_sources()
            self.thread_entry_var.set(str(threads))
            mode = "PC en uso" if threads == min(2, logical) else "Toda potencia" if threads == logical else "Manual"
            self.resources_value.configure(text=f"{threads} / {logical} hilos · {mode}")
            for value, button in self.mode_buttons.items():
                button.configure(style="Accent.TButton" if value == threads else "Stop.TButton")
            self.resource_note.configure(text="Guardado; se aplicará en la próxima llamada al modelo.", fg=COLORES["verde"])
            self._append_log(f"Recursos de Ollama configurados: {threads}/{logical} hilos CPU; GPU en máximo automático.")
        except OSError as exc:
            messagebox.showerror("No se pudo guardar", f"No pude actualizar config/.env: {exc}")

    def _refresh_sources(self):
        keys = {"FRED": "FRED_API_KEY", "Alpha Vantage": "ALPHAVANTAGE_KEY",
                "Finnhub": "FINNHUB_KEY", "Alpaca paper": "ALPACA_KEY"}
        self.sources["yfinance"].configure(text="Incluida", fg=COLORES["verde"])
        for label, key in keys.items():
            ready = bool(self.env.get(key))
            self.sources[label].configure(text="Clave cargada" if ready else "Sin clave", fg=COLORES["verde"] if ready else COLORES["ambar"])

    def _append_log(self, text: str):
        line = text.rstrip()
        if not line:
            return
        tag = "error" if any(word in line.lower() for word in ("error", "fallo", "inválida")) else "action" if "Iteración " in line else "info" if any(word in line for word in ("Estado:", "Recursos", "Configuración cargada")) else None
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n", tag)
        self.log.see("end")
        # Evita que la vista acumule un registro de tamaño ilimitado.
        if float(self.log.index("end-1c").split(".")[0]) > 5000:
            self.log.delete("1.0", "1001.0")
        self.log.configure(state="disabled")
        if "Iteración " in line:
            import re
            m = re.search(r"Iteración (\d+):\s*([^\s]+)", line)
            if m:
                self.iteration = int(m.group(1))
                self.iter_value.configure(text=f"{self.iteration:04d}")
                self.last_action = m.group(2)
                self.action_value.configure(text=self.last_action[:18])
                self._refresh_activity_chart()
        self.after(1500, self._refresh_machine_stats)
        if "Detención ordenada" in line or "Detenido por el usuario" in line:
            self._set_agent_state("Detenido")
        if "Se superó el límite" in line:
            self._set_agent_state("Detenido · límite de espacio")
        if "PAUSA:" in line:
            self._set_agent_state("Pausado · solicitudes repetidas")

    def _load_saved_progress(self):
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            number = state.get("iteracion")
            if isinstance(number, int):
                self.iteration = number
                self.iter_value.configure(text=f"{number:04d}")
        except (OSError, ValueError, AttributeError):
            pass

    def _load_saved_activity(self):
        """Muestra al abrir la app el estado y el informe ya guardados en disco."""
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            self._append_log(f"Estado recuperado: iteración {state.get('iteracion', '—')}.")
            output = str(state.get("ultima_salida", "")).strip()
            if output:
                self._append_log("Última salida real guardada:")
                for line in output.splitlines():
                    self._append_log(line)
            invalid = sum(1 for item in state.get("acciones_recientes", [])
                          if "Acción inválida" in str(item.get("resultado", "")))
            if invalid:
                self._append_log(f"Diagnóstico: {invalid} de las últimas acciones guardadas fueron inválidas; revisar selección de acciones del planificador.")
            report = BASE / "informes" / f"informe_{int(state.get('iteracion', 0)):04d}.md"
            if report.exists():
                text = report.read_text(encoding="utf-8", errors="replace")
                real = re.search(r"## Resultado real\s*```\s*\n(.*?)\n```", text, re.S)
                interpretation = re.search(r"## Interpretación del modelo \(no verificada\)\s*\n(.*?)(?=\n## |\Z)", text, re.S)
                if real:
                    self._append_log(f"Informe {report.name} · resultado real:")
                    for line in real.group(1).splitlines():
                        self._append_log(line)
                if interpretation and interpretation.group(1).strip():
                    self._append_log("Interpretación del modelo (no verificada):")
                    self._append_log(interpretation.group(1).strip())
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self._append_log(f"No se pudo cargar el estado/informe guardado: {exc}")

    def _set_agent_state(self, state: str):
        self.agent_state = state
        active = state.startswith("En ejecución") or state.startswith("Detención solicitada")
        self.status_var.set(state)
        self.agent_dot.configure(fg=COLORES["verde"] if active else COLORES["suave"] if state == "Detenido" else COLORES["ambar"])
        if self.process is None or self.process.poll() is not None:
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
        else:
            self.start_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal")

    def start_agent(self):
        if self.process and self.process.poll() is None:
            return
        if not AGENTE.exists():
            self._append_log(f"ERROR: no se encuentra {AGENTE}")
            return
        python = Path(r"C:\iatrading_venv\Scripts\python.exe")
        if not python.exists():
            python = Path(sys.executable)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["IATRADING_STOP_FILE"] = str(BASE / "logs" / ".detener_desde_ui")
        stop_path = Path(env["IATRADING_STOP_FILE"])
        stop_path.unlink(missing_ok=True)
        try:
            self.process = subprocess.Popen([str(python), "-u", str(AGENTE)], cwd=BASE, env=env,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            text=True, encoding="utf-8", errors="replace", bufsize=1,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            self._append_log(f"ERROR al iniciar el agente: {exc}")
            return
        self.stop_requested = False
        self.auto_start_pending = False
        self._set_agent_state("En ejecución · preparando ciclo")
        self._append_log("Interfaz: proceso del agente iniciado; esperando diagnóstico inicial…")
        threading.Thread(target=self._read_process, args=(self.process,), daemon=True).start()

    def _read_process(self, process: subprocess.Popen):
        assert process.stdout is not None
        for line in process.stdout:
            self.events.put(("line", line))
        code = process.wait()
        self.events.put(("exit", str(code)))

    def stop_agent(self):
        if not self.process or self.process.poll() is not None:
            self._set_agent_state("Detenido")
            return
        Path(self.process_env_stop_path()).touch()
        self.stop_requested = True
        self._set_agent_state("Detención solicitada · terminará el ciclo actual")
        self._append_log("Solicitud de parada enviada. El agente completará la iteración activa y cerrará de forma ordenada.")

    def process_env_stop_path(self) -> str:
        return str(BASE / "logs" / ".detener_desde_ui")

    def _drain_events(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._append_log(value)
                if "Iteración " in value:
                    self._set_agent_state("En ejecución · ciclo activo")
                if "Detención ordenada" in value:
                    self._set_agent_state("Detenido")
            elif kind == "exit":
                self.process = None
                if self.agent_state != "Detenido" and not self.agent_state.startswith(("Detenido ·", "Pausado ·")):
                    self._set_agent_state("Detenido" if value == "0" else f"Detenido · salida {value}")
                self._append_log(f"Proceso finalizado (código {value}).")
            elif kind in ("health", "usage", "machine"):
                self._handle_extra_event(kind, value)
        self.after(150, self._drain_events)

    def _check_ollama(self):
        threading.Thread(target=self._probe_ollama, daemon=True).start()
        threading.Thread(target=self._probe_usage, daemon=True).start()

    def _probe_ollama(self):
        try:
            with urlopen(OLLAMA_TAGS, timeout=3) as response:
                import json
                data = json.loads(response.read().decode("utf-8"))
            names = [model.get("name", "") for model in data.get("models", [])]
            found = any(name == MODELO or name.startswith(MODELO + ":") for name in names)
            self.events.put(("health", "connected|" + ("model" if found else "missing")))
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            self.events.put(("health", "offline|" + str(exc)))

    def _probe_usage(self):
        try:
            result = subprocess.run(["ollama", "ps"], capture_output=True, text=True, timeout=4,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            lines = [line.strip() for line in result.stdout.splitlines() if MODELO in line]
            self.events.put(("usage", lines[0] if lines else "Sin inferencia en curso"))
        except (OSError, subprocess.SubprocessError):
            self.events.put(("usage", "No se pudo consultar ollama ps."))

    def _periodic_health(self):
        self._check_ollama()
        self._update_disk()
        if self.winfo_exists():
            self.after(15000, self._periodic_health)

    def _update_disk(self):
        try:
            total = sum(p.stat().st_size for p in BASE.rglob("*") if p.is_file())
            self.disk_value.configure(text=f"{total / (1024**3):.2f} / 2.00 GB")
        except OSError:
            self.disk_value.configure(text="No disponible")

    def _handle_extra_event(self, kind: str, value: str):
        if kind == "machine":
            try:
                data = json.loads(value)
                self.cpu_value.configure(text=f"{float(data['cpu']):.1f} % uso")
                self.memory_value.configure(text=f"{float(data['used']):.2f} / {float(data['total']):.2f} GB")
            except (ValueError, KeyError, TypeError):
                self.cpu_value.configure(text="No disponible")
                self.memory_value.configure(text="No disponible")
            self.process_value.configure(text=("Activo · PID " + str(self.process.pid)) if self.process and self.process.poll() is None else "Detenido")
        elif kind == "health":
            if value.startswith("connected|"):
                self.offline_checks = 0
                self.ollama_ok = True
                self.model_found = value.endswith("model")
                self.health_var.set("Ollama conectado · API local")
                self.ollama_value.configure(text="Conectado", fg=COLORES["verde"])
                self.model_value.configure(text="Disponible" if self.model_found else "No instalado", fg=COLORES["verde"] if self.model_found else COLORES["ambar"])
                if self.auto_start_pending and self.model_found:
                    self.after(300, self.start_agent)
            else:
                self.ollama_ok = False
                self.model_found = False
                self.health_var.set("Ollama no responde en localhost:11434")
                self.ollama_value.configure(text="Sin conexión", fg=COLORES["rojo"])
                self.model_value.configure(text="No verificable", fg=COLORES["suave"])
                self._recover_ollama()
        elif kind == "usage":
            text = value
            if len(text) > 30:
                text = text[:27] + "…"
            self.gpu_value.configure(text=text, fg=COLORES["acento"] if "GPU" in value else COLORES["suave"])

    def open_folder(self):
        try:
            os.startfile(str(BASE))
        except (AttributeError, OSError) as exc:
            self._append_log(f"No se pudo abrir la carpeta: {exc}")

    def _close(self):
        if self.process and self.process.poll() is None:
            answer = messagebox.askyesno("Agente activo", "El agente sigue ejecutándose. ¿Solicitar una parada ordenada y cerrar la interfaz?")
            if not answer:
                return
            self.stop_agent()
        self.destroy()

    def schedule_restart(self):
        """Muestra aviso de 30s antes de reiniciar; Esc cancela también Windows."""
        if self.shutdown_dialog and self.shutdown_dialog.winfo_exists():
            return
        dialog = tk.Toplevel(self)
        self.shutdown_dialog = dialog
        dialog.title("Reinicio programado")
        dialog.configure(bg=COLORES["panel"])
        dialog.geometry("440x190")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()
        dialog.protocol("WM_DELETE_WINDOW", self._cancel_shutdown)
        self.shutdown_seconds = 30
        self.shutdown_command_issued = False
        self.shutdown_label = tk.Label(
            dialog, bg=COLORES["panel"], fg=COLORES["texto"],
            font=("Segoe UI Semibold", 12), justify="center",
            text="Reinicio pendiente\nPulsa Esc para cancelar.")
        self.shutdown_label.pack(expand=True, fill="both", padx=20, pady=12)
        ttk.Button(dialog, text="Cancelar reinicio (Esc)", style="Stop.TButton",
                   command=self._cancel_shutdown).pack(pady=(0, 16))
        self._shutdown_tick()

    def _shutdown_tick(self):
        if not self.shutdown_dialog or not self.shutdown_dialog.winfo_exists():
            return
        if self.shutdown_seconds <= 0:
            self._issue_restart()
            return
        self.shutdown_label.configure(
            text=f"Reinicio pendiente en {self.shutdown_seconds} segundos\nPulsa Esc para cancelar.")
        self.shutdown_seconds -= 1
        self.shutdown_after_id = self.after(1000, self._shutdown_tick)

    def _issue_restart(self):
        now = time.monotonic()
        while self.restart_history and now - self.restart_history[0] >= 600:
            self.restart_history.popleft()
        if len(self.restart_history) >= 10:
            self._append_log("Reinicio cancelado: alcanzado el límite de 10 intentos en 10 minutos.")
            self._cancel_shutdown()
            return
        self.restart_history.append(now)
        self.shutdown_command_issued = True
        self._append_log(f"Reinicio de Windows iniciado ({len(self.restart_history)}/10 en 10 min). Esc cancela durante el apagado.")
        try:
            subprocess.Popen(["shutdown.exe", "/r", "/t", "30", "/c",
                              "IATRADING: reinicio por fallo de conectividad. Pulsa Esc en la interfaz para cancelar."],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.shutdown_label.configure(text="Reinicio de Windows en curso\nPulsa Esc para cancelarlo.")
            self.shutdown_after_id = self.after(1000, self._shutdown_tick)
        except OSError as exc:
            self._append_log(f"No se pudo programar el reinicio: {exc}")
            self._cancel_shutdown()

    def _recover_ollama(self):
        if self.restart_check_after_id:
            return
        self.offline_checks += 1
        if self.offline_checks < 3:
            self._append_log(f"Ollama no responde; comprobación {self.offline_checks}/3. Se reintentará en 15 s.")
            self.restart_check_after_id = self.after(15000, self._retry_ollama)
            return
        self.offline_checks = 0
        self.restart_check_after_id = None
        self.schedule_restart()

    def _retry_ollama(self):
        self.restart_check_after_id = None
        self._check_ollama()

    def _cancel_shutdown(self, _event=None):
        if self.shutdown_after_id:
            self.after_cancel(self.shutdown_after_id)
            self.shutdown_after_id = None
        if self.shutdown_command_issued:
            try:
                subprocess.run(["shutdown.exe", "/a"], timeout=5,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               check=False, capture_output=True)
                self._append_log("Reinicio de Windows cancelado mediante Esc.")
            except (OSError, subprocess.SubprocessError) as exc:
                self._append_log(f"No se pudo cancelar el reinicio: {exc}")
            self.shutdown_command_issued = False
        if self.shutdown_dialog and self.shutdown_dialog.winfo_exists():
            self.shutdown_dialog.grab_release()
            self.shutdown_dialog.destroy()
        self.shutdown_dialog = None
        return "break"


if __name__ == "__main__":
    app = IATradingUI()
    app.mainloop()
