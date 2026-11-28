"""
Herramientas verificadas para IATRADING. El modelo NO escribe código: elige una acción
de este módulo y sus parámetros. Todas devuelven texto con resultados reales.
"""
import csv
import hashlib
import json
import os
import pathlib
import shutil
import tempfile
from datetime import datetime

import numpy as np
import pandas as pd

BASE = pathlib.Path(".")  # lo fija el agente (carpeta IATRADING)
COLS_EXP = ["fecha", "accion", "ticker", "params", "sharpe_train", "sharpe_test",
            "sharpe_bh_test", "ret_anual_test", "max_dd_test", "cambios_test", "comision", "split",
            "slippage", "periodo", "observaciones", "dataset_hash", "dataset_hash_scope",
            "folds_json", "protocolo"]
COLS_EXP_REQUERIDAS = ["fecha", "accion", "ticker", "params"]
VERSION_PROTOCOLO = "wf5-v2"
MIN_DIAS_FOLD = 63


def _datos() -> pathlib.Path:
    return BASE / "datos"


def _cargar() -> pd.DataFrame:
    p = _datos() / "precios.csv"
    if not p.exists():
        raise FileNotFoundError("No existe datos/precios.csv: ejecuta primero la acción 'descargar'.")
    return pd.read_csv(p, index_col=0, parse_dates=True).sort_index()


def _serie(ticker):
    px = _cargar()
    t = str(ticker).upper().strip()
    if t not in px.columns:
        raise ValueError(f"El ticker {t} no está en los datos. Disponibles: {list(px.columns)}")
    return px[t].dropna(), t


def _periodos_anuales(ticker: str) -> int:
    return 365 if str(ticker).upper().endswith("-USD") else 252


def _metricas(r: pd.Series, periodos=252):
    r = r.dropna()
    if len(r) < 20:
        return None
    eq = (1 + r).cumprod()
    ann = float(eq.iloc[-1] ** (periodos / len(r)) - 1) if eq.iloc[-1] > 0 else -1.0
    vol = float(r.std() * np.sqrt(periodos))
    downside = float(np.sqrt(np.square(np.minimum(r, 0.0)).mean()) * np.sqrt(periodos))
    dd = float((eq / eq.cummax() - 1).min())
    daily_var = float(r.quantile(0.05))
    daily_cvar = float(r[r <= daily_var].mean()) if (r <= daily_var).any() else daily_var
    return {
        "cagr": round(ann, 4),
        "vol_anual": round(vol, 4),
        "sharpe": round(float(r.mean() / r.std() * np.sqrt(periodos)), 3) if r.std() > 0 else 0.0,
        "sortino": round(float(r.mean() * periodos / downside), 3) if downside > 0 else 0.0,
        "max_dd": round(dd, 4),
        "calmar": round(ann / abs(dd), 3) if dd < 0 else 0.0,
        "var_95_diario": round(daily_var, 4),
        "cvar_95_diario": round(daily_cvar, 4),
        "dias_positivos_pct": round(float((r > 0).mean()), 3),
        "dias": int(len(r)),
    }


def _registrar(fila: dict):
    _datos().mkdir(parents=True, exist_ok=True)
    p = _datos() / "experimentos.csv"
    filas = []
    if p.exists():
        with p.open("r", newline="", encoding="utf-8") as f:
            for anterior in csv.DictReader(f):
                if all(anterior.get(c) is not None and "\x00" not in anterior[c] for c in COLS_EXP_REQUERIDAS):
                    filas.append({c: anterior.get(c) or "" for c in COLS_EXP})
    filas.append(fila)
    temporal = None
    try:
        with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=p.parent,
                                         prefix=f".{p.name}.", suffix=".tmp", delete=False) as f:
            temporal = pathlib.Path(f.name)
            w = csv.DictWriter(f, fieldnames=COLS_EXP)
            w.writeheader()
            w.writerows(filas)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporal, p)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def reparar_experimentos():
    """Migra el histórico, conserva un respaldo y elimina filas corruptas o duplicadas."""
    p = _datos() / "experimentos.csv"
    if not p.exists():
        return 0
    filas, descartadas = [], 0
    with p.open("r", newline="", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        migrar = not set(COLS_EXP).issubset(set(lector.fieldnames or []))
        for fila in lector:
            if all(fila.get(c) is not None and "\x00" not in fila[c] for c in COLS_EXP_REQUERIDAS):
                limpia = {c: fila.get(c) or "" for c in COLS_EXP}
                if limpia["protocolo"] == VERSION_PROTOCOLO and not limpia["dataset_hash_scope"]:
                    nuevo_hash = _hash_datos(limpia["ticker"])
                    if nuevo_hash:
                        limpia["dataset_hash"] = nuevo_hash
                        limpia["dataset_hash_scope"] = "ticker-series-v1"
                filas.append(limpia)
            else:
                descartadas += 1
    vistos = set()
    unicas = []
    for fila in filas:
        try:
            params = json.dumps(json.loads(fila["params"]), sort_keys=True, separators=(",", ":"))
        except (ValueError, TypeError):
            params = fila["params"]
        clave = (fila["accion"], fila["ticker"].upper(), params, fila.get("comision", ""),
                 fila.get("split", ""), fila.get("slippage", ""), fila.get("dataset_hash", ""),
                 fila.get("protocolo", ""))
        if clave in vistos:
            descartadas += 1
            continue
        vistos.add(clave)
        unicas.append(fila)
    if descartadas or migrar or len(unicas) != len(filas):
        respaldo = _datos() / f"experimentos_pre_research_{datetime.now():%Y%m%d_%H%M%S}.csv"
        if not respaldo.exists():
            shutil.copy2(p, respaldo)
        temporal = None
        try:
            with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=p.parent,
                                             prefix=f".{p.name}.", suffix=".tmp", delete=False) as f:
                temporal = pathlib.Path(f.name)
                w = csv.DictWriter(f, fieldnames=COLS_EXP)
                w.writeheader()
                w.writerows(unicas)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporal, p)
        finally:
            if temporal is not None:
                temporal.unlink(missing_ok=True)
    return descartadas


def _parametros_experimento(accion, params):
    """Normaliza los parámetros de la regla; la comisión y el split se comparan aparte."""
    if accion == "backtest_cruce":
        return {"corta": int(params.get("corta", 20)), "larga": int(params.get("larga", 100))}
    if accion == "backtest_rsi":
        return {"periodo": int(params.get("periodo", 14)),
                "bajo": float(params.get("bajo", 30)), "alto": float(params.get("alto", 55))}
    if accion == "backtest_estacional":
        return {"tipo": str(params.get("tipo", "dia_semana")), "valor": int(params.get("valor", 0))}
    return {}


def _protocolo_experimento(params):
    comision = float(params.get("comision", 0.0005))
    split = float(params.get("split", 0.5))
    slippage = float(params.get("slippage", 0.0005))
    return (round(max(0.0, min(0.02, comision)), 8),
            round(max(0.35, min(0.85, split)), 8),
            round(max(0.0, min(0.02, slippage)), 8))


def _hash_datos(ticker=None) -> str:
    p = _datos() / "precios.csv"
    if not p.exists():
        return ""
    if ticker:
        try:
            serie = _cargar()[str(ticker).upper().strip()].dropna()
            contenido = pd.util.hash_pandas_object(serie, index=True).values.tobytes()
            return hashlib.sha256(contenido).hexdigest()[:16]
        except (KeyError, ValueError):
            pass
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def experimento_ya_ejecutado(accion, params):
    p = _datos() / "experimentos.csv"
    if not p.exists() or not accion.startswith("backtest_"):
        return False
    ticker = str(params.get("ticker", "SPY")).upper().strip()
    clave = _parametros_experimento(accion, params)
    comision, split, slippage = _protocolo_experimento(params)
    dataset_hash = _hash_datos(ticker)
    with p.open("r", newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            try:
                if fila.get("accion") != accion or fila.get("ticker", "").upper() != ticker:
                    continue
                anterior = json.loads(fila["params"])
                comision_anterior = float(fila.get("comision") or 0.0005)
                split_anterior = float(fila.get("split") or 0.7)
                slippage_anterior = float(fila.get("slippage") or 0.0005)
                if fila.get("protocolo") != VERSION_PROTOCOLO:
                    continue
                same_data = (fila.get("dataset_hash_scope") == "ticker-series-v1"
                             and fila.get("dataset_hash") == dataset_hash)
                if (anterior == clave and round(comision_anterior, 8) == comision
                        and round(split_anterior, 8) == split and round(slippage_anterior, 8) == slippage
                        and same_data):
                    return True
            except (KeyError, TypeError, json.JSONDecodeError):
                continue
    return False


def _evaluar(accion, t, params, px, pos, comision, split, slippage=0.0005):
    comision = float(max(0.0, min(0.02, comision)))
    slippage = float(max(0.0, min(0.02, slippage)))
    split = float(max(0.35, min(0.85, split)))
    ret = px.pct_change()
    periodos = _periodos_anuales(t)
    pos = pos.reindex(px.index).fillna(0.0).shift(1).fillna(0.0)  # se opera al día siguiente: sin sesgo de anticipación
    friction = comision + slippage
    est = pos * ret - pos.diff().abs().fillna(0.0) * friction
    corte = int(len(px) * split)
    if corte < 1 or len(px) - corte < MIN_DIAS_FOLD * 3:
        return f"Datos insuficientes para walk-forward: {len(px)} observaciones; se requieren 3 ventanas OOS de {MIN_DIAS_FOLD} sesiones."
    oos_n = len(px) - corte
    n_folds = min(5, oos_n // MIN_DIAS_FOLD)
    bounds = np.linspace(corte, len(px), n_folds + 1, dtype=int)
    folds = []
    out = [f"{accion} {t} {json.dumps(params, ensure_ascii=False)} | protocolo={VERSION_PROTOCOLO} | "
           f"costos por cambio: comisión={comision:.4%} + slippage={slippage:.4%} | "
           f"warmup histórico={split:.0%} | hash_datos_ticker={_hash_datos(t)} (ticker-series-v1)",
           "Retorno anual compuesto (CAGR); cada posición se aplica al día siguiente; costos por unidad de turnover."]
    for j in range(n_folds):
        a, b = int(bounds[j]), int(bounds[j + 1])
        idx = px.index[a:b]
        fold_pos = pos.loc[idx]
        fold_turnover = fold_pos.diff().abs().fillna(abs(float(fold_pos.iloc[0])))
        strategy_r = fold_pos * ret.loc[idx] - fold_turnover * friction
        # Cada ventana OOS empieza y termina en efectivo; incluye costo de entrada/salida.
        if len(strategy_r):
            strategy_r.iloc[-1] -= abs(float(fold_pos.iloc[-1])) * friction
        bench_r = ret.loc[idx].copy()
        # Benchmark comparable: compra inicial y liquidación al cierre de cada ventana.
        if len(bench_r):
            bench_r.iloc[0] -= friction
            bench_r.iloc[-1] -= friction
        em, bm = _metricas(strategy_r, periodos), _metricas(bench_r, periodos)
        changes = int(fold_turnover.sum() + abs(float(fold_pos.iloc[-1])))
        folds.append({"ventana": j + 1, "inicio": str(idx[0].date()), "fin": str(idx[-1].date()),
                      "sesiones": len(idx), "estrategia": em, "benchmark": bm, "cambios": changes})
        out.append(f"[OOS {j+1}/{n_folds} {idx[0].date()}→{idx[-1].date()}] estrategia={em} | "
                   f"comprar_y_mantener={bm} | cambios={changes}")
    valid = [f for f in folds if f["estrategia"] and f["benchmark"]]
    if valid:
        diffs = [f["estrategia"]["sharpe"] - f["benchmark"]["sharpe"] for f in valid]
        beats = sum(d > 0 for d in diffs)
        total_changes = sum(f["cambios"] for f in valid)
        med_strategy = float(np.median([f["estrategia"]["sharpe"] for f in valid]))
        med_bench = float(np.median([f["benchmark"]["sharpe"] for f in valid]))
        worst_dd = min(f["estrategia"]["max_dd"] for f in valid)
        median_cagr = float(np.median([f["estrategia"]["cagr"] for f in valid]))
        out.append(f"[AGREGADO OOS] Sharpe mediano estrategia={med_strategy:.3f}; benchmark={med_bench:.3f}; "
                   f"ventanas superadas={beats}/{len(valid)}; cambios={total_changes}; "
                   f"CAGR mediano={median_cagr:.2%}; peor drawdown={worst_dd:.2%}.")
        if len(valid) < 3 or total_changes < 30:
            verdict = "NO CONCLUYENTE: faltan ventanas válidas o cambios de posición."
        elif beats >= len(valid) - 1:
            verdict = "Señal preliminar consistente en ventanas OOS; requiere otros activos, costos mayores y prueba prospectiva."
        else:
            verdict = "No hay evidencia consistente de superar al benchmark en ventanas OOS."
        out.append("Veredicto de investigación (no es recomendación): " + verdict)
        initial = _metricas(est.iloc[1:corte], periodos)
        _registrar({
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "accion": accion, "ticker": t,
            "params": json.dumps(params, sort_keys=True),
            "sharpe_train": initial["sharpe"] if initial else "",
            "sharpe_test": round(med_strategy, 3), "sharpe_bh_test": round(med_bench, 3),
            "ret_anual_test": round(median_cagr, 4), "max_dd_test": round(worst_dd, 4),
            "cambios_test": total_changes, "comision": comision, "split": split,
            "slippage": slippage, "periodo": f"{folds[0]['inicio']}..{folds[-1]['fin']}",
            "observaciones": sum(f["sesiones"] for f in folds), "dataset_hash": _hash_datos(t),
            "dataset_hash_scope": "ticker-series-v1",
            "folds_json": json.dumps(folds, ensure_ascii=False, separators=(",", ":")),
            "protocolo": VERSION_PROTOCOLO,
        })
    else:
        out.append("Veredicto de investigación: datos insuficientes para estimar métricas.")
    return "\n".join(out)


# ----------------------------- acciones -----------------------------

def descargar(tickers, anios=10):
    """Descarga precios diarios ajustados con yfinance y los fusiona en datos/precios.csv."""
    import yfinance as yf
    if isinstance(tickers, str):
        tickers = [x.strip() for x in tickers.split(",")]
    tickers = [str(t).upper().strip() for t in tickers if str(t).strip()][:12]
    if not tickers:
        raise ValueError("Lista de tickers vacía.")
    anios = int(max(1, min(30, anios)))
    df = yf.download(tickers, period=f"{anios}y", auto_adjust=True, progress=False)
    close = df["Close"] if "Close" in df else df
    if isinstance(close, pd.Series):
        close = close.to_frame(tickers[0])
    close = close.dropna(how="all")
    if close.empty:
        raise RuntimeError("yfinance no devolvió datos (revisa tickers o conexión).")
    _datos().mkdir(parents=True, exist_ok=True)
    p = _datos() / "precios.csv"
    if p.exists():
        old = pd.read_csv(p, index_col=0, parse_dates=True)
        close = old.drop(columns=[c for c in close.columns if c in old.columns]).join(close, how="outer")
    close.sort_index().to_csv(p)
    lineas = [f"Guardado datos/precios.csv: {len(close)} filas, {close.shape[1]} activos"]
    for c in close.columns:
        s = close[c].dropna()
        lineas.append(f"  {c}: {len(s)} datos, {s.index[0].date()} a {s.index[-1].date()}, nulos={int(close[c].isna().sum())}")
    return "\n".join(lineas)


def estadisticas():
    """Rentabilidad compuesta, riesgo, calidad de datos y estacionalidad descriptiva."""
    px = _cargar()
    ret = px.pct_change().dropna(how="all")
    rows = {}
    for ticker in px.columns:
        series = ret[ticker].dropna()
        metrics = _metricas(series, _periodos_anuales(ticker))
        rows[ticker] = metrics or {"cagr": None, "vol_anual": None, "sharpe": None,
                                   "sortino": None, "max_dd": None, "calmar": None,
                                   "var_95_diario": None, "cvar_95_diario": None, "dias_positivos_pct": None,
                                   "dias": len(series)}
    t = pd.DataFrame.from_dict(rows, orient="index")
    t["nulos_pct"] = (px.isna().mean() * 100).round(2)
    t["ultima_fecha"] = {ticker: str(px[ticker].dropna().index[-1].date()) if px[ticker].notna().any() else "sin datos"
                         for ticker in px.columns}
    dia = (ret.groupby(ret.index.dayofweek).mean() * 100).rename(index={0: "lun", 1: "mar", 2: "mié", 3: "jue", 4: "vie"})
    mes = ret.groupby(ret.index.month).mean() * 100
    return (f"Periodo {px.index[0].date()} a {px.index[-1].date()}, {len(px)} filas. "
            "CAGR geométrico; volatilidad anualizada; ratios sin tasa libre de riesgo.\n"
            f"== Rentabilidad y riesgo por activo ==\n{t.round(3).to_string()}\n"
            f"== Retorno medio diario (%) por día de la semana ==\n{dia.round(3).to_string()}\n"
            f"== Retorno medio diario (%) por mes ==\n{mes.round(3).to_string()}")


def backtest_cruce(ticker, corta=20, larga=100, comision=0.0005, slippage=0.0005, split=0.5):
    """Largo cuando la media móvil corta supera a la larga."""
    px, t = _serie(ticker)
    corta, larga = int(max(2, min(200, corta))), int(max(3, min(400, larga)))
    if corta >= larga:
        raise ValueError("corta debe ser menor que larga.")
    pos = (px.rolling(corta).mean() > px.rolling(larga).mean()).astype(float)
    return _evaluar("backtest_cruce", t, {"corta": corta, "larga": larga}, px, pos, comision, split, slippage)


def backtest_rsi(ticker, periodo=14, bajo=30, alto=55, comision=0.0005, slippage=0.0005, split=0.5):
    """Entra cuando el RSI cae bajo 'bajo' y sale cuando supera 'alto'."""
    px, t = _serie(ticker)
    periodo = int(max(2, min(100, periodo)))
    d = px.diff()
    up = d.clip(lower=0).ewm(alpha=1 / periodo, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / periodo, adjust=False).mean()
    rsi = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    pos, est = np.zeros(len(px)), 0.0
    for i, v in enumerate(rsi.values):
        if not np.isnan(v):
            if est == 0 and v < bajo:
                est = 1.0
            elif est == 1 and v > alto:
                est = 0.0
        pos[i] = est
    return _evaluar("backtest_rsi", t, {"periodo": periodo, "bajo": bajo, "alto": alto}, px,
                    pd.Series(pos, index=px.index), comision, split, slippage)


def backtest_estacional(ticker, tipo="dia_semana", valor=0, comision=0.0005, slippage=0.0005, split=0.5):
    """Largo solo en un día de la semana (0=lun..4=vie) o en un mes (1..12)."""
    px, t = _serie(ticker)
    if tipo not in ("dia_semana", "mes"):
        raise ValueError("tipo debe ser 'dia_semana' o 'mes'.")
    valor = int(valor)
    sig = pd.Series(px.index.dayofweek if tipo == "dia_semana" else px.index.month, index=px.index).shift(-1)
    pos = (sig == valor).astype(float)
    return _evaluar("backtest_estacional", t, {"tipo": tipo, "valor": valor}, px, pos, comision, split, slippage)


def _persistir_registros(ruta: pathlib.Path, registros: list[dict], clave: str):
    """Upsert de registros en CSV; preserva los snapshots previos de noticias."""
    existentes = []
    if ruta.exists():
        try:
            existentes = pd.read_csv(ruta).fillna("").to_dict("records")
        except (pd.errors.ParserError, UnicodeDecodeError, OSError):
            existentes = []
    por_id = {str(row.get(clave, "")): row for row in existentes if row.get(clave)}
    for row in registros:
        por_id[str(row[clave])] = row
    if not por_id:
        if ruta.exists() and ruta.stat().st_size < 4:
            ruta.unlink(missing_ok=True)
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(por_id.values()).to_csv(ruta, index=False)


def _publicacion(it: dict):
    content = it.get("content") or {}
    value = it.get("providerPublishTime") or content.get("pubDate") or content.get("displayTime")
    if not value:
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            return pd.to_datetime(float(value), unit="s", utc=True)
        stamp = pd.Timestamp(value)
        return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")
    except (TypeError, ValueError, OverflowError):
        return None


def _evento_noticia(ticker: str, article: dict, close: pd.Series):
    """Estudio close-to-close posterior; no atribuye causalidad al titular."""
    published = pd.Timestamp(article["fecha_utc"]).tz_convert("America/New_York")
    sessions = pd.DatetimeIndex(pd.to_datetime(close.index).date)
    day = pd.Timestamp(published.date())
    exact = int(sessions.searchsorted(day, side="left"))
    if exact < len(sessions) and sessions[exact] == day:
        # Antes de apertura: la siguiente observación disponible es la reacción del día.
        if published.hour < 9 or (published.hour == 9 and published.minute < 30):
            base_i, target_i = exact - 1, exact
        # En sesión o después del cierre: empezar desde el cierre de ese día evita
        # atribuir al titular movimientos ocurridos antes de su publicación.
        else:
            base_i, target_i = exact, exact + 1
    else:
        target_i = exact
        base_i = target_i - 1
    if base_i < 0 or target_i >= len(close):
        return None
    base = float(close.iloc[base_i])
    if base <= 0:
        return None
    history = close.pct_change().iloc[max(1, base_i - 60):base_i].dropna()
    sigma = float(history.std()) if len(history) >= 20 else float("nan")
    horizons = {}
    for days in (1, 3, 5):
        end_i = target_i + days - 1
        if end_i >= len(close):
            horizons[f"ret_{days}d"] = ""
            horizons[f"z_{days}d"] = ""
            continue
        ret = float(close.iloc[end_i] / base - 1)
        z = ret / (sigma * np.sqrt(days)) if sigma > 0 else float("nan")
        horizons[f"ret_{days}d"] = round(ret, 6)
        horizons[f"z_{days}d"] = round(z, 3) if np.isfinite(z) else ""
    return {
        "evento_id": article["noticia_id"], "ticker": ticker,
        "fecha_evento": str(sessions[target_i].date()), "sentimiento": article["sentimiento"],
        "titular": article["titular"], "medio": article["medio"], "url": article["url"],
        "sigma_diaria_previa": round(sigma, 6) if np.isfinite(sigma) else "",
        **horizons,
    }


def noticias(ticker):
    """Archiva titulares con fecha y mide retornos close-to-close posteriores."""
    import yfinance as yf
    from textblob import TextBlob
    t = str(ticker).upper().strip()
    items = yf.Ticker(t).news or []
    px, _ = _serie(t)
    titulares = []
    for it in items:
        content = it.get("content") or {}
        title = content.get("title") or it.get("title") or ""
        if not title:
            continue
        published = _publicacion(it)
        if published is None:
            continue
        provider = content.get("provider") or {}
        if not isinstance(provider, dict):
            provider = {}
        url_data = content.get("clickThroughUrl") or content.get("canonicalUrl") or {}
        url = url_data.get("url", "") if isinstance(url_data, dict) else str(url_data)
        article_id = content.get("id") or it.get("id")
        if not article_id:
            article_id = hashlib.sha256(f"{t}|{published.isoformat()}|{title}|{url}".encode()).hexdigest()[:20]
        sentiment = float(TextBlob(title).sentiment.polarity)
        article = {"noticia_id": str(article_id), "ticker": t, "fecha_utc": published.isoformat(),
                   "titular": title[:500], "medio": provider.get("displayName", it.get("publisher", "")),
                   "sentimiento": round(sentiment, 4), "url": url}
        titulares.append(article)
    news_path = _datos() / "noticias.csv"
    _persistir_registros(news_path, titulares, "noticia_id")
    # Reintenta titulares archivados que todavía no tenían suficiente precio futuro.
    archived = []
    if news_path.exists():
        try:
            archived = pd.read_csv(news_path).fillna("").to_dict("records")
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            pass
    archived = [a for a in archived if str(a.get("ticker", "")).upper() == t]
    eventos, casos = [], []
    for article in archived:
        try:
            article["sentimiento"] = float(article.get("sentimiento", 0))
            event = _evento_noticia(t, article, px)
        except (TypeError, ValueError, KeyError):
            event = None
        if event:
            eventos.append(event)
            z_values = [abs(float(event[k])) for k in ("z_1d", "z_3d") if event.get(k) not in (None, "")]
            if z_values and max(z_values) >= 2.5:
                event["alerta_magnitud"] = round(max(z_values), 2)
                event["criterio_alerta"] = "|retorno| >= 2.5 sigma histórica; no causalidad"
                casos.append(event)
    _persistir_registros(_datos() / "eventos_noticias.csv", eventos, "evento_id")
    _persistir_registros(_datos() / "casos_estudio.csv", casos, "evento_id")
    if not titulares:
        if eventos:
            return f"No llegaron titulares nuevos para {t}; se recalcularon {len(eventos)} eventos de los archivos locales."
        return f"Sin titulares nuevos para {t}; los titulares archivados aún no tienen suficientes sesiones de precio futuro."
    lineas = [f"{t}: {len(titulares)} titulares con fecha archivados; {len(eventos)} con ventana de precio calculable; "
              f"{len(casos)} alertas de magnitud (umbral descriptivo de 2.5 sigma)."]
    by_id = {event["evento_id"]: event for event in eventos}
    for item in titulares[:6]:
        lineas.append(f"[{item['fecha_utc']}] sentimiento={item['sentimiento']:+.2f} {item['medio']}: {item['titular'][:135]}")
        event = by_id.get(item["noticia_id"])
        if not event:
            lineas.append("  sin ventana de precio posterior dentro de los datos descargados.")
            continue
        lineas.append(f"  evento {event['fecha_evento']}: D+1={event['ret_1d']} (z={event['z_1d']}), "
                      f"D+3={event['ret_3d']} (z={event['z_3d']}), D+5={event['ret_5d']}")
    lineas.append("Método: retornos diarios close-to-close posteriores comparados con volatilidad previa de 60 sesiones. "
                   "El feed ofrece noticias recientes y el sentimiento automático es solo un proxy léxico en inglés; "
                   "la asociación no prueba que el titular causó el movimiento.")
    if casos:
        lineas.append("Casos para revisión manual guardados en datos/casos_estudio.csv.")
    return "\n".join(lineas)


def resumen_noticias(ticker=None):
    """Resume asociaciones históricas observadas; no hace inferencia causal."""
    p = _datos() / "eventos_noticias.csv"
    if not p.exists():
        return "No hay eventos de noticias archivados; ejecuta noticias(ticker) para comenzar la colección prospectiva."
    try:
        d = pd.read_csv(p).dropna(subset=["ticker", "sentimiento"])
    except (pd.errors.EmptyDataError, pd.errors.ParserError):
        return "No hay eventos de noticias con precios posteriores archivados todavía; los titulares capturados permanecen en noticias.csv."
    if ticker:
        d = d[d.ticker.astype(str).str.upper() == str(ticker).upper()]
    if d.empty:
        return "No hay eventos de noticias para el filtro solicitado."
    d["sentimiento"] = pd.to_numeric(d.sentimiento, errors="coerce")
    for col in ("ret_1d", "ret_3d", "ret_5d"):
        d[col] = pd.to_numeric(d[col], errors="coerce")
    lineas = [f"Eventos observados: {len(d)}; tickers={', '.join(sorted(d.ticker.unique()))}.",
              "Retornos medios posteriores por signo de sentimiento (muestra observacional, sin causalidad):"]
    for label, mask in (("negativo", d.sentimiento < -0.05), ("neutro", d.sentimiento.between(-0.05, 0.05)),
                        ("positivo", d.sentimiento > 0.05)):
        group = d[mask]
        if group.empty:
            lineas.append(f"{label}: n=0")
            continue
        means = {col: float(group[col].mean()) for col in ("ret_1d", "ret_3d", "ret_5d")}
        positive = float((group.ret_1d > 0).mean()) if group.ret_1d.notna().any() else float("nan")
        lineas.append(f"{label}: n={len(group)}, media D+1={means['ret_1d']:.2%}, D+3={means['ret_3d']:.2%}, "
                      f"D+5={means['ret_5d']:.2%}, proporción D+1 positiva={positive:.1%}.")
    p_cases = _datos() / "casos_estudio.csv"
    if p_cases.exists():
        try:
            cases = pd.read_csv(p_cases).fillna("")
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            cases = pd.DataFrame()
        if ticker:
            if not cases.empty:
                cases = cases[cases.ticker.astype(str).str.upper() == str(ticker).upper()]
        lineas.append(f"Alertas de magnitud guardadas: {len(cases)} (umbral 2.5 sigma; revisar titular/contexto antes de interpretarlas).")
        for _, row in cases.tail(5).iterrows():
            lineas.append(f"  {row['fecha_evento']} {row['ticker']} z={row.get('alerta_magnitud','')} D+1={row.get('ret_1d','')}: {str(row.get('titular',''))[:120]}")
    lineas.append("El proveedor entrega snapshots recientes, por lo que esta serie está sesgada por cobertura y selección. No usar para operar sin archivo de noticias completo y prueba prospectiva.")
    return "\n".join(lineas)


def fred(serie="DGS10", ultimas=10):
    """Descarga una serie macro de FRED (necesita FRED_API_KEY) y la guarda en datos/."""
    import requests
    clave = os.environ.get("FRED_API_KEY")
    if not clave:
        raise RuntimeError("Falta FRED_API_KEY.")
    r = requests.get("https://api.stlouisfed.org/fred/series/observations",
                     params={"series_id": str(serie).upper(), "api_key": clave, "file_type": "json"}, timeout=30)
    r.raise_for_status()
    obs = pd.DataFrame(r.json()["observations"])[["date", "value"]]
    obs["value"] = pd.to_numeric(obs["value"], errors="coerce")
    obs = obs.dropna()
    _datos().mkdir(parents=True, exist_ok=True)
    obs.to_csv(_datos() / f"fred_{str(serie).upper()}.csv", index=False)
    return f"FRED {serie}: {len(obs)} observaciones ({obs.date.iloc[0]} a {obs.date.iloc[-1]}). Últimas:\n" \
           + obs.tail(int(max(1, min(30, ultimas)))).to_string(index=False)


def resumen_experimentos(top=5):
    p = _datos() / "experimentos.csv"
    if not p.exists():
        return "Experimentos realizados: 0"
    historico = pd.read_csv(p).dropna(subset=["accion", "ticker", "params"])
    if "protocolo" in historico.columns:
        protocol = historico["protocolo"].astype("string").fillna("")
        d = historico[protocol == VERSION_PROTOCOLO].copy()
    else:
        d = historico.iloc[0:0].copy()
    legacy = len(historico) - len(d)
    if d.empty:
        return f"Experimentos comparables ({VERSION_PROTOCOLO}): 0. Histórico de otro protocolo conservado, pero excluido del ranking: {legacy}."
    mejores = d.sort_values("sharpe_test", ascending=False).head(top)
    l = [f"Experimentos únicos comparables ({VERSION_PROTOCOLO}): {len(d)}; histórico anterior excluido: {legacy}.",
         "Mejores por Sharpe mediano OOS — exploratorios, corregir por selección múltiple:"]
    for _, r in mejores.iterrows():
        l.append(f"  {r['accion']} {r['ticker']} {r['params']}: Sharpe mediano={r['sharpe_test']} "
                 f"(benchmark={r['sharpe_bh_test']}), CAGR mediano={r['ret_anual_test']}, "
                 f"peor DD={r['max_dd_test']}, cambios={r['cambios_test']}, fecha={r.get('periodo','')}")
    recientes = d.tail(8)
    l.append("Experimentos más recientes:")
    for _, r in recientes.iterrows():
        l.append(f"  {r['accion']} {r['ticker']} {r['params']} -> Sharpe OOS={r['sharpe_test']}, "
                 f"benchmark={r['sharpe_bh_test']}, costes={r.get('comision','')}+{r.get('slippage','')}, "
                 f"ventanas={r.get('periodo','')}, cambios={r['cambios_test']}")
    p_cases = _datos() / "casos_estudio.csv"
    if p_cases.exists():
        try:
            cases = pd.read_csv(p_cases).fillna("")
            l.append(f"Casos de noticias con movimiento >=2.5 sigma (alertas descriptivas): {len(cases)}. "
                     "Consulta resumen_noticias; no implica causalidad.")
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            pass
    return "\n".join(l)


def estado_resumen() -> str:
    p = _datos() / "precios.csv"
    if p.exists():
        px = pd.read_csv(p, index_col=0, parse_dates=True)
        l = [f"Precios: {len(px)} sesiones, {', '.join(px.columns)}; {px.index[0].date()} a {px.index[-1].date()}. "
             f"Último dato={px.index[-1].date()}; agrega símbolos nuevos con descargar(tickers=...)."]
    else:
        l = ["Precios descargados: NO. Primero descarga los símbolos del universo de investigación."]
    l.append(resumen_experimentos())
    p_news = _datos() / "eventos_noticias.csv"
    if p_news.exists():
        try:
            n = pd.read_csv(p_news)
            l.append(f"Estudio de noticias: {len(n)} eventos archivados en eventos_noticias.csv; "
                     f"casos de estudio en casos_estudio.csv. Cobertura actual desde que se ejecuta la acción noticias.")
        except (pd.errors.EmptyDataError, pd.errors.ParserError):
            l.append("Estudio de noticias iniciado, sin filas legibles todavía.")
    else:
        l.append("Estudio de noticias: aún no hay archivo prospectivo; acción noticias(ticker) comienza la captura.")
    return "\n".join(l)


ACCIONES = {
    "descargar": descargar, "estadisticas": estadisticas, "backtest_cruce": backtest_cruce,
    "backtest_rsi": backtest_rsi, "backtest_estacional": backtest_estacional,
    "noticias": noticias, "resumen_noticias": resumen_noticias,
    "fred": fred, "resumen_experimentos": resumen_experimentos,
}
