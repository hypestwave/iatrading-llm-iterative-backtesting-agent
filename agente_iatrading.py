"""
Orquestador iterativo IATRADING para Ollama (Windows).

El modelo NO escribe código: en cada iteración elige una acción de herramientas.py y sus
parámetros (JSON). El script la ejecuta, guarda informe y memoria, y repite.

Uso: python agente_iatrading.py   (junto a herramientas.py y prompt_sistema.md)
Detener: Ctrl+C. Retoma desde memoria/estado.json y memoria/memoria.md.
"""
import json
import os
import pathlib
import ctypes
import tempfile
import sys
import time
from datetime import datetime

import requests

import herramientas as H

MODELO = "qwen2.5:3b"
OLLAMA_URL = "http://localhost:11434/api/chat"
PAUSA_SEG = 0
LIMITE_BYTES = 2 * 1024**3   # 2 GB
CONDENSAR_CADA = 5
MAX_MEMORIA_CHARS = 3000
MAX_SALIDA_CHARS = 3000
CONSERVAR_INFORMES = 40
CONSERVAR_BACKUPS_MEMORIA = 3
MAX_ERRORES_SEGUIDOS = 3
_INSTANCE_MUTEX = None

AQUI = pathlib.Path(__file__).resolve().parent
home = pathlib.Path.home()
escritorio = home / "Desktop"
if not escritorio.exists():
    escritorio = home / "OneDrive" / "Desktop"
BASE = escritorio / "IATRADING"
for sub in ("datos", "informes", "logs", "memoria", "config"):
    (BASE / sub).mkdir(parents=True, exist_ok=True)
H.BASE = BASE

MEMORIA = BASE / "memoria" / "memoria.md"
ESTADO = BASE / "memoria" / "estado.json"

CLAVES = ["ALPACA_KEY", "ALPACA_SECRET", "FRED_API_KEY", "ALPHAVANTAGE_KEY", "FINNHUB_KEY"]
FUENTES = {
    "yfinance (precios y noticias)": None,
    "FRED (macroeconomía)": "FRED_API_KEY",
    "Alpha Vantage": "ALPHAVANTAGE_KEY",
    "Finnhub": "FINNHUB_KEY",
    "Alpaca (paper)": "ALPACA_KEY",
}


def cargar_env(reportar=True):
    ruta = BASE / "config" / ".env"
    if not ruta.exists():
        if reportar:
            print("AVISO: no existe config/.env. Sin claves solo funcionará yfinance.")
        return
    for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            k, v = linea.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                os.environ[k] = v
    if reportar:
        print(f"Configuración cargada desde: {ruta}")


def fuentes_texto() -> str:
    return "\n".join(f"- {n}: " + ("disponible" if v is None or os.environ.get(v) else "sin clave")
                     for n, v in FUENTES.items())


def redactar(texto: str) -> str:
    for k in CLAVES:
        v = os.environ.get(k)
        if v and len(v) > 6:
            texto = texto.replace(v, "***")
    return texto


def escritura_atomica(ruta: pathlib.Path, texto: str):
    """Escribe junto al destino y reemplaza solo cuando el archivo quedó completo."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=ruta.parent,
                                         prefix=f".{ruta.name}.", suffix=".tmp", delete=False) as f:
            temporal = pathlib.Path(f.name)
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporal, ruta)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def leer_texto_sano(ruta: pathlib.Path):
    if not ruta.exists():
        return None
    texto = ruta.read_text(encoding="utf-8")
    if "\x00" in texto:
        return None
    return texto


def cargar_prompt() -> str:
    for c in (AQUI / "prompt_sistema.md", BASE / "prompt_sistema.md", BASE / "config" / "prompt_sistema.md"):
        if c.exists():
            return c.read_text(encoding="utf-8")
    sys.exit("No encuentro prompt_sistema.md junto al agente.")


def tam_carpeta() -> int:
    return sum(f.stat().st_size for f in BASE.rglob("*") if f.is_file())


def llamar(mensajes, formato_json=True) -> str:
    # Los botones de la UI escriben estos valores en el .env; releerlos permite
    # aplicar el cambio en la siguiente petición a Ollama sin reiniciar el agente.
    cargar_env(reportar=False)
    nucleos = os.cpu_count() or 1
    try:
        hilos_cpu = int(os.environ.get("IATRADING_CPU_THREADS", ""))
    except ValueError:
        hilos_cpu = 0
    if hilos_cpu < 1:
        try:
            fraccion_cpu = float(os.environ.get("IATRADING_CPU_FRACTION", "0.5"))
        except ValueError:
            fraccion_cpu = 0.5
        hilos_cpu = max(1, int(nucleos * min(1.0, max(0.01, fraccion_cpu))))
    hilos_cpu = min(nucleos, max(1, hilos_cpu))
    try:
        capas_gpu = int(os.environ.get("IATRADING_GPU_LAYERS", "-1"))
    except ValueError:
        capas_gpu = -1
    cuerpo = {"model": MODELO, "messages": mensajes, "stream": False,
              "options": {"temperature": 0.2, "num_ctx": 4096, "num_predict": 256,
                          "num_thread": hilos_cpu, "num_gpu": capas_gpu},
              "keep_alive": "30m"}
    if formato_json:
        cuerpo["format"] = "json"
    r = requests.post(OLLAMA_URL, json=cuerpo, timeout=600)
    r.raise_for_status()
    return r.json()["message"]["content"]


def leer_estado():
    texto = leer_texto_sano(ESTADO)
    if texto:
        try:
            estado = json.loads(texto)
            if isinstance(estado, dict) and isinstance(estado.get("iteracion"), int) and isinstance(estado.get("ultima_salida"), str):
                return estado
        except (json.JSONDecodeError, TypeError):
            pass

    # El estado puede reconstruirse desde el informe válido más reciente.
    import re
    informes = sorted((BASE / "informes").glob("informe_*.md"), reverse=True)
    for informe in informes:
        contenido = leer_texto_sano(informe)
        if not contenido:
            continue
        m = re.match(r"# Iteración (\d+) —", contenido)
        if not m:
            continue
        resultado = re.search(r"## Resultado real\s*```\s*\n(.*?)\n```", contenido, re.S)
        return {"iteracion": int(m.group(1)),
                "ultima_salida": resultado.group(1) if resultado else "[Estado recuperado del informe válido más reciente.]"}
    return {"iteracion": 0, "ultima_salida": "(primera iteración; estado recuperado)"}


def recuperar_memoria():
    actual = leer_texto_sano(MEMORIA)
    if actual is not None:
        return actual
    copias = sorted((BASE / "memoria").glob("memoria_backup_*.md"), reverse=True)
    for copia in copias:
        texto = leer_texto_sano(copia)
        if texto:
            escritura_atomica(MEMORIA, texto)
            print(f"Memoria recuperada desde {copia.name}.")
            return texto
    escritura_atomica(MEMORIA, "Memoria reconstruida: no había una copia de respaldo legible.\n")
    return leer_texto_sano(MEMORIA)


def condensar_memoria():
    if not MEMORIA.exists():
        return
    texto = MEMORIA.read_text(encoding="utf-8")
    msg = [{"role": "system", "content": "Eres un editor técnico. Responde solo con el texto condensado, en español."},
           {"role": "user", "content": "Condensa estas notas en máximo 25 líneas. Conserva hipótesis probadas o descartadas, "
                                        "decisiones y próximos pasos. Elimina repeticiones.\n\n" + texto}]
    nuevo = llamar(msg, formato_json=False)
    if len(nuevo.strip()) < 80:
        return
    escritura_atomica(BASE / "memoria" / f"memoria_backup_{datetime.now():%Y%m%d_%H%M%S}.md", texto)
    escritura_atomica(MEMORIA, nuevo)


def podar():
    for sub, patron, n in (("informes", "informe_*.md", CONSERVAR_INFORMES), ("logs", "iter_*", CONSERVAR_INFORMES),
                           ("memoria", "memoria_backup_*.md", CONSERVAR_BACKUPS_MEMORIA)):
        archivos = sorted((BASE / sub).glob(patron), key=lambda f: f.stat().st_mtime)
        for f in archivos[:-n]:
            f.unlink(missing_ok=True)


def iteracion(estado):
    n = estado["iteracion"] + 1
    memoria = recuperar_memoria()[-MAX_MEMORIA_CHARS:]
    usuario = (f"ITERACIÓN {n}\n\n== ESTADO REAL (verificado por el sistema) ==\n{H.estado_resumen()}\n\n"
               f"== FUENTES ==\n{fuentes_texto()}\n\n== MEMORIA ==\n{memoria}\n\n"
               f"== ACCIONES RECIENTES (no repitas intentos con los mismos parámetros) ==\n{estado.get('acciones_recientes', [])[-4:]}\n\n"
               f"== RESULTADO DE LA ACCIÓN ANTERIOR ==\n{estado['ultima_salida']}\n\nResponde solo con el JSON indicado.")
    crudo = llamar([{"role": "system", "content": cargar_prompt()}, {"role": "user", "content": usuario}])
    escritura_atomica(BASE / "logs" / f"iter_{n:04d}_respuesta.json", crudo)
    try:
        r = json.loads(crudo)
        accion, params = r.get("accion"), r.get("parametros") or {}
        if not isinstance(params, dict):
            raise ValueError("'parametros' debe ser un objeto")
    except (json.JSONDecodeError, ValueError, AttributeError) as e:
        msg = f"[Tu respuesta no fue un JSON válido: {e}. Usa el formato indicado.]"
        escritura_atomica(BASE / "informes" / f"informe_{n:04d}.md",
                          f"# Iteración {n} — FALLO DE FORMATO\n\n{msg}\n\n## Respuesta cruda del modelo\n```\n{redactar(crudo)[:1500]}\n```\n")
        estado.update(iteracion=n, ultima_salida=msg)
        print(f"[{datetime.now():%H:%M:%S}] Iteración {n}: respuesta inválida del modelo")
        return estado

    clave_solicitada = json.dumps([accion, params], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    repeticiones = int(estado.get("repeticiones_iguales", 0)) + 1 if estado.get("ultima_accion_clave") == clave_solicitada else 0
    accion_solicitada, params_solicitados = accion, params
    solicitud_repetida = repeticiones >= 1
    experimento_duplicado = (
        isinstance(accion, str) and accion in H.ACCIONES and accion.startswith("backtest_")
        and H.experimento_ya_ejecutado(accion, params)
    )
    sustituida = False

    if not isinstance(accion, str) or accion not in H.ACCIONES:
        salida = f"[Acción inválida '{accion}'. Opciones: {', '.join(H.ACCIONES)}]"
    elif solicitud_repetida or experimento_duplicado:
        # Evita gastar un ciclo en un backtest bloqueado y da al planificador
        # evidencia fresca para elegir una prueba distinta en la siguiente vuelta.
        motivo = "solicitud repetida" if solicitud_repetida else "experimento ya registrado"
        accion, params = "resumen_experimentos", {}
        try:
            resumen = H.ACCIONES[accion](**params)
        except Exception as e:
            resumen = f"[ERROR en {accion}: {type(e).__name__}: {e}]"
        salida = (f"[RECUPERACIÓN AUTOMÁTICA: se omitió {motivo} "
                  f"({accion_solicitada} {params_solicitados}); se consultó el histórico.]\n{resumen}")
        repeticiones = 0
        sustituida = True
    else:
        try:
            salida = H.ACCIONES[accion](**params)
        except Exception as e:  # el error vuelve al modelo en la siguiente iteración
            salida = f"[ERROR en {accion}: {type(e).__name__}: {e}]"
    estado["ultima_accion_clave"] = json.dumps([accion, params], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    estado["repeticiones_iguales"] = repeticiones
    salida = redactar(salida)[-MAX_SALIDA_CHARS:]
    recientes = estado.setdefault("acciones_recientes", [])
    recientes.append({"accion": accion, "parametros": params, "resultado": salida[:420]})
    estado["acciones_recientes"] = recientes[-8:]
    estado["repeticiones_bloqueadas"] = 0

    if r.get("memoria_nueva") and not sustituida:
        previa = recuperar_memoria()
        escritura_atomica(MEMORIA, previa + f"\n## Iteración {n} ({datetime.now():%Y-%m-%d %H:%M})\nAcción: {accion} {json.dumps(params)}\n"
                          f"{redactar(str(r['memoria_nueva']))}\n")
    objetivo = "Recuperación automática: consultar experimentos registrados" if sustituida else r.get("objetivo_iteracion", "")
    solicitud = (f"\n\n## Solicitud repetida u obsoleta\nEl modelo solicitó `{accion_solicitada}` "
                 f"con `{json.dumps(params_solicitados, ensure_ascii=False)}`; se sustituyó por una consulta del histórico."
                 if sustituida else "")
    lectura = ("El modelo repitió una solicitud. Se consultó el resumen determinista del histórico; "
               "la interpretación anterior no se aplica a esta recuperación."
               if sustituida else redactar(str(r.get("informe", ""))))
    escritura_atomica(BASE / "informes" / f"informe_{n:04d}.md",
        f"# Iteración {n} — {objetivo}\n\n"
        f"**Acción:** `{accion}` **Parámetros:** `{json.dumps(params, ensure_ascii=False)}`{solicitud}\n\n"
        f"## Resultado real\n```\n{salida}\n```\n\n"
        f"## Interpretación del modelo (no verificada)\n{lectura}\n")

    estado.update(iteracion=n, ultima_salida=salida, detener_por_bloqueo=False)
    print(f"[{datetime.now():%H:%M:%S}] Iteración {n}: {accion} {params}")
    if n % CONDENSAR_CADA == 0:
        condensar_memoria()
    podar()
    print(f"Informe guardado: informes/informe_{n:04d}.md", flush=True)
    for linea in salida.splitlines():
        print(f"  {linea}", flush=True)
    print(f"Lectura del modelo (hipótesis no verificada): {lectura}", flush=True)
    return estado


def recuperar_tras_bloqueo(estado):
    """Al reanudar tras duplicados, genera evidencia fresca antes de volver al modelo."""
    n = estado["iteracion"] + 1
    accion = "resumen_experimentos"
    params = {}
    try:
        salida = H.ACCIONES[accion](**params)
    except Exception as e:
        salida = f"[ERROR al recuperar el ciclo bloqueado: {type(e).__name__}: {e}]"
    salida = redactar(salida)[-MAX_SALIDA_CHARS:]
    estado["acciones_recientes"] = (estado.get("acciones_recientes", []) + [
        {"accion": accion, "parametros": params, "resultado": salida[:420]}
    ])[-8:]
    estado.update(
        iteracion=n,
        ultima_salida=salida,
        ultima_accion_clave=json.dumps([accion, params], sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        repeticiones_iguales=0,
        repeticiones_bloqueadas=0,
        detener_por_bloqueo=False,
    )
    objetivo = "Recuperar el ciclo pausado consultando los experimentos registrados antes de proponer otra prueba"
    escritura_atomica(BASE / "informes" / f"informe_{n:04d}.md",
        f"# Iteración {n} — Recuperación tras intentos repetidos\n\n"
        f"**Acción:** `{accion}` **Parámetros:** `{{}}`\n\n"
        f"## Objetivo\n{objetivo}.\n\n## Resultado real\n```\n{salida}\n```\n\n"
        "## Nota\nConsulta determinista generada al reanudar; el modelo aún no ha elegido una prueba.\n")
    escritura_atomica(ESTADO, json.dumps(estado, ensure_ascii=False, indent=2))
    print(f"Recuperación tras pausa: iteración {n}, resumen reciente consultado; todavía no se ejecutó otro backtest.", flush=True)
    print(f"Informe guardado: informes/informe_{n:04d}.md", flush=True)


def main():
    global _INSTANCE_MUTEX
    if os.name == "nt":
        _INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(None, True, "Local\\IATRADING_AGENT_SINGLE_INSTANCE")
        if ctypes.windll.kernel32.GetLastError() == 183:
            print("Ya hay un agente IATRADING activo; esta instancia se cierra sin iniciar otro ciclo.", flush=True)
            return
    cargar_env()
    estado = leer_estado()
    # Un reinicio manual inicia un nuevo bloque de reintentos.
    estado["fallos_consecutivos"] = 0
    reanudar_bloqueo = bool(estado.get("detener_por_bloqueo"))
    # El reinicio explícito limpia la pausa, pero primero consulta evidencia real.
    estado["detener_por_bloqueo"] = False
    if not reanudar_bloqueo:
        estado["repeticiones_bloqueadas"] = 0
    recuperar_memoria()
    descartadas = H.reparar_experimentos()
    if descartadas:
        print(f"Se descartaron {descartadas} fila(s) corrupta(s) de experimentos.csv.")
    escritura_atomica(ESTADO, json.dumps(estado, ensure_ascii=False, indent=2))
    if reanudar_bloqueo:
        recuperar_tras_bloqueo(estado)
    try:
        hilos = int(os.environ.get("IATRADING_CPU_THREADS", ""))
    except ValueError:
        hilos = 0
    if hilos < 1:
        try:
            fraccion = float(os.environ.get("IATRADING_CPU_FRACTION", "0.5"))
        except ValueError:
            fraccion = 0.5
        hilos = max(1, int((os.cpu_count() or 1) * min(1.0, max(0.01, fraccion))))
    hilos = min(os.cpu_count() or 1, max(1, hilos))
    print(f"Carpeta: {BASE}\nModelo: {MODELO}\nEstado: listo; Ollama procesa una iteración a la vez.\n"
          f"Recursos de inferencia: {hilos}/{os.cpu_count() or 1} hilos CPU; GPU en máximo automático.\n"
          f"Fuentes:\n{fuentes_texto()}\nCtrl+C para detener.", flush=True)
    fallos_seguidos = 0
    while True:
        archivo_parada = os.environ.get("IATRADING_STOP_FILE")
        if archivo_parada and pathlib.Path(archivo_parada).exists():
            pathlib.Path(archivo_parada).unlink(missing_ok=True)
            print("Detención ordenada solicitada; agente detenido entre iteraciones.", flush=True)
            break
        if tam_carpeta() > LIMITE_BYTES:
            print("Se superó el límite de 2 GB. Deteniendo.")
            break
        try:
            estado = iteracion(estado)
            fallos_seguidos = 0
            estado["fallos_consecutivos"] = 0
            escritura_atomica(ESTADO, json.dumps(estado, ensure_ascii=False, indent=2))
            if estado.get("detener_por_bloqueo"):
                break
        except KeyboardInterrupt:
            print("Detenido por el usuario.")
            break
        except Exception as e:
            fallos_seguidos += 1
            mensaje = redactar(f"[Error del orquestador: {type(e).__name__}: {e}]")
            estado.update(ultima_salida=mensaje, fallos_consecutivos=fallos_seguidos)
            escritura_atomica(ESTADO, json.dumps(estado, ensure_ascii=False, indent=2))
            print(f"Error en la iteración ({fallos_seguidos}/{MAX_ERRORES_SEGUIDOS}): {mensaje}", flush=True)
            if fallos_seguidos >= MAX_ERRORES_SEGUIDOS:
                print("PAUSA: Ollama u otra dependencia falló varias veces. Corrige la causa y vuelve a iniciar.", flush=True)
                break
            time.sleep(min(60, 5 * (2 ** (fallos_seguidos - 1))))
        time.sleep(PAUSA_SEG)


if __name__ == "__main__":
    main()
