"""
Herramientas verificadas para IATRADING. El modelo NO escribe código: elige una acción
de este módulo y sus parámetros. Todas devuelven texto con resultados reales.
"""
import csv
import json
import os
import pathlib
import tempfile
from datetime import datetime

import numpy as np
import pandas as pd

BASE = pathlib.Path(".")  # lo fija el agente (carpeta IATRADING)
COLS_EXP = ["fecha", "accion", "ticker", "params", "sharpe_train", "sharpe_test",
            "sharpe_bh_test", "ret_anual_test", "max_dd_test", "cambios_test", "comision", "split"]
COLS_EXP_ANTIGUAS = COLS_EXP[:-2]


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


def _metricas(r: pd.Series):
    r = r.dropna()
    if len(r) < 30:
        return None
    ann = float(r.mean() * 252)
    vol = float(r.std() * np.sqrt(252))
    eq = (1 + r).cumprod()
    return {
        "ret_anual": round(ann, 4),
        "vol_anual": round(vol, 4),
        "sharpe": round(ann / vol, 3) if vol > 0 else 0.0,
        "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
        "dias": int(len(r)),
    }


def _registrar(fila: dict):
    _datos().mkdir(parents=True, exist_ok=True)
    p = _datos() / "experimentos.csv"
    filas = []
    if p.exists():
        with p.open("r", newline="", encoding="utf-8") as f:
            for anterior in csv.DictReader(f):
                if all(anterior.get(c) is not None and "\x00" not in anterior[c] for c in COLS_EXP_ANTIGUAS):
                    limpia = {c: anterior[c] for c in COLS_EXP_ANTIGUAS}
                    limpia["comision"] = anterior.get("comision") or ""
                    limpia["split"] = anterior.get("split") or ""
                    filas.append(limpia)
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
    """Elimina filas ilegibles y reescribe el CSV de forma atómica si hace falta."""
    p = _datos() / "experimentos.csv"
    if not p.exists():
        return 0
    filas, descartadas = [], 0
    with p.open("r", newline="", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        migrar = not set(COLS_EXP).issubset(set(lector.fieldnames or []))
        for fila in lector:
            if all(fila.get(c) is not None and "\x00" not in fila[c] for c in COLS_EXP_ANTIGUAS):
                limpia = {c: fila[c] for c in COLS_EXP_ANTIGUAS}
                limpia["comision"] = fila.get("comision") or ""
                limpia["split"] = fila.get("split") or ""
                filas.append(limpia)
            else:
                descartadas += 1
    if descartadas or migrar:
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
    split = float(params.get("split", 0.7))
    return round(max(0.0, min(0.02, comision)), 8), round(max(0.5, min(0.9, split)), 8)


def experimento_ya_ejecutado(accion, params):
    p = _datos() / "experimentos.csv"
    if not p.exists() or not accion.startswith("backtest_"):
        return False
    ticker = str(params.get("ticker", "SPY")).upper().strip()
    clave = _parametros_experimento(accion, params)
    comision, split = _protocolo_experimento(params)
    with p.open("r", newline="", encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            try:
                if fila.get("accion") != accion or fila.get("ticker", "").upper() != ticker:
                    continue
                anterior = json.loads(fila["params"])
                comision_anterior = float(fila.get("comision") or 0.0005)
                split_anterior = float(fila.get("split") or 0.7)
                if anterior == clave and round(comision_anterior, 8) == comision and round(split_anterior, 8) == split:
                    return True
            except (KeyError, TypeError, json.JSONDecodeError):
                continue
    return False


def _evaluar(accion, t, params, px, pos, comision, split):
    comision = float(max(0.0, min(0.02, comision)))
    split = float(max(0.5, min(0.9, split)))
    ret = px.pct_change()
    pos = pos.reindex(px.index).fillna(0.0).shift(1).fillna(0.0)  # se opera al día siguiente: sin sesgo de anticipación
    est = pos * ret - pos.diff().abs().fillna(0.0) * comision
    corte = int(len(px) * split)
    out = [f"{accion} {t} {json.dumps(params)} comisión={comision} split={split}"]
    res = {}
    for nombre, sl in (("entrenamiento", slice(1, corte)), ("prueba_fuera_de_muestra", slice(corte, None))):
        e, b = _metricas(est.iloc[sl]), _metricas(ret.iloc[sl])
        cam = int((pos.iloc[sl].diff().abs() > 0).sum())
        res[nombre] = (e, b, cam)
        out.append(f"[{nombre}] estrategia={e} | comprar_y_mantener={b} | cambios_de_posición={cam}")
    e_tr = res["entrenamiento"][0]
    e_te, b_te, cam_te = res["prueba_fuera_de_muestra"]
    if e_te and b_te:
        _registrar({
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "accion": accion, "ticker": t,
            "params": json.dumps(params), "sharpe_train": e_tr["sharpe"] if e_tr else "",
            "sharpe_test": e_te["sharpe"], "sharpe_bh_test": b_te["sharpe"],
            "ret_anual_test": e_te["ret_anual"], "max_dd_test": e_te["max_dd"], "cambios_test": cam_te,
            "comision": comision, "split": split,
        })
        if cam_te < 30:
            v = "NO CONCLUYENTE: muy pocos cambios de posición fuera de muestra."
        elif e_te["sharpe"] > b_te["sharpe"]:
            v = "Supera a comprar y mantener fuera de muestra (aún sin validar robustez ni otros activos)."
        else:
            v = "NO supera a comprar y mantener fuera de muestra."
        out.append("Veredicto automático: " + v)
    else:
        out.append("Veredicto automático: datos insuficientes en algún tramo.")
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
    """Retorno, volatilidad, Sharpe y estacionalidad (día de semana y mes) por activo."""
    px = _cargar()
    ret = px.pct_change().dropna(how="all")
    t = pd.DataFrame({"ret_anual": ret.mean() * 252, "vol_anual": ret.std() * np.sqrt(252)})
    t["sharpe"] = t["ret_anual"] / t["vol_anual"]
    dia = (ret.groupby(ret.index.dayofweek).mean() * 100).rename(index={0: "lun", 1: "mar", 2: "mié", 3: "jue", 4: "vie"})
    mes = ret.groupby(ret.index.month).mean() * 100
    return (f"Periodo {px.index[0].date()} a {px.index[-1].date()}, {len(px)} filas\n"
            f"== Resumen anual ==\n{t.round(3).to_string()}\n"
            f"== Retorno medio diario (%) por día de la semana ==\n{dia.round(3).to_string()}\n"
            f"== Retorno medio diario (%) por mes ==\n{mes.round(3).to_string()}")


def backtest_cruce(ticker, corta=20, larga=100, comision=0.0005, split=0.7):
    """Largo cuando la media móvil corta supera a la larga."""
    px, t = _serie(ticker)
    corta, larga = int(max(2, min(200, corta))), int(max(3, min(400, larga)))
    if corta >= larga:
        raise ValueError("corta debe ser menor que larga.")
    pos = (px.rolling(corta).mean() > px.rolling(larga).mean()).astype(float)
    return _evaluar("backtest_cruce", t, {"corta": corta, "larga": larga}, px, pos, comision, split)


def backtest_rsi(ticker, periodo=14, bajo=30, alto=55, comision=0.0005, split=0.7):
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
                    pd.Series(pos, index=px.index), comision, split)


def backtest_estacional(ticker, tipo="dia_semana", valor=0, comision=0.0005, split=0.7):
    """Largo solo en un día de la semana (0=lun..4=vie) o en un mes (1..12)."""
    px, t = _serie(ticker)
    if tipo not in ("dia_semana", "mes"):
        raise ValueError("tipo debe ser 'dia_semana' o 'mes'.")
    valor = int(valor)
    sig = pd.Series(px.index.dayofweek if tipo == "dia_semana" else px.index.month, index=px.index).shift(-1)
    pos = (sig == valor).astype(float)
    return _evaluar("backtest_estacional", t, {"tipo": tipo, "valor": valor}, px, pos, comision, split)


def noticias(ticker):
    """Titulares recientes (yfinance) y sentimiento medio con TextBlob (solo fiable en inglés)."""
    import yfinance as yf
    t = str(ticker).upper().strip()
    items = yf.Ticker(t).news or []
    titulos = []
    for it in items:
        titulo = it.get("title") or (it.get("content") or {}).get("title")
        if titulo:
            titulos.append(titulo)
    if not titulos:
        return f"Sin titulares disponibles para {t}."
    from textblob import TextBlob
    pol = [TextBlob(x).sentiment.polarity for x in titulos]
    lineas = [f"{t}: {len(titulos)} titulares, sentimiento medio={np.mean(pol):.3f}"]
    lineas += [f"  ({p:+.2f}) {x[:110]}" for x, p in list(zip(titulos, pol))[:5]]
    lineas.append("Nota: pocos titulares = no concluyente; esto es solo un snapshot, no una serie histórica.")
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
    d = pd.read_csv(p).dropna(subset=["accion", "ticker", "params"])
    mejores = d.sort_values("sharpe_test", ascending=False).head(top)
    l = [f"Experimentos realizados: {len(d)} (cuantas más variantes, mayor riesgo de falsos positivos)",
         "Mejores por Sharpe fuera de muestra:"]
    for _, r in mejores.iterrows():
        l.append(f"  {r['accion']} {r['ticker']} {r['params']}: sharpe_test={r['sharpe_test']} "
                 f"(comprar_y_mantener={r['sharpe_bh_test']}), cambios={r['cambios_test']}")
    recientes = d.tail(8)
    l.append("Experimentos más recientes:")
    for _, r in recientes.iterrows():
        l.append(f"  {r['accion']} {r['ticker']} {r['params']} -> Sharpe prueba={r['sharpe_test']}, "
                 f"comprar_y_mantener={r['sharpe_bh_test']}, cambios={r['cambios_test']}")
    return "\n".join(l)


def estado_resumen() -> str:
    p = _datos() / "precios.csv"
    if p.exists():
        px = pd.read_csv(p, index_col=0, parse_dates=True)
        l = [f"Datos descargados: SÍ ({', '.join(px.columns)}; {px.index[0].date()} a {px.index[-1].date()}). "
             "No vuelvas a descargar salvo para añadir activos nuevos."]
    else:
        l = ["Datos descargados: NO. La acción obligatoria ahora es 'descargar'."]
    l.append(resumen_experimentos())
    return "\n".join(l)


ACCIONES = {
    "descargar": descargar, "estadisticas": estadisticas, "backtest_cruce": backtest_cruce,
    "backtest_rsi": backtest_rsi, "backtest_estacional": backtest_estacional,
    "noticias": noticias, "fred": fred, "resumen_experimentos": resumen_experimentos,
}
