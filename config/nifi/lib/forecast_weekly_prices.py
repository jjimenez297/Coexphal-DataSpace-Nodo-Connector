"""
================================================================================
Predicción de precios semanales de pepino — MODELO ESTACIONAL — 3 escenarios
================================================================================
Modelo estacional multiplicativo que incluye:

  (1) estandar ESTACIONAL con perfil relativo intra-anual:
      El precio de cada semana se normaliza respecto a la media de SU año antes
      de agregarse. Así el patrón estacional (verano barato / invierno caro)
      emerge correctamente aunque el verano tenga pocas observaciones.

  (2) ESCENARIOS por REGLAS DE NEGOCIO EXPLÍCITAS:
      El potencial productivo (1-5) determina un ajuste de precio fijo y
      transparente (ver BUSINESS_RULES). Sustituye a la elasticidad calibrada
      (que resultaba demasiado plana). favorable usa condiciones óptimas y desfavorable
      condiciones adversas, generando una separación realista y accionable.

  (3) TENDENCIA anclada a AÑOS RECIENTES:
      El nivel de precios se fija con los últimos TREND_RECENT_YEARS años, para
      no arrastrar los precios bajos de los primeros años de la serie.

  (4) ESCASEZ ASIMÉTRICA en el escenario 'desfavorable':
      El business_factor está topado en 1.22 (nivel 1). Cuando el estándar ya
      está en ese tope, el peor caso no tiene margen y colapsa sobre el estándar.
      WORST_SCARCITY_EXTRA actúa POR ENCIMA del business_factor, garantizando
      que el 'desfavorable' SIEMPRE se separe del estándar de forma asimétrica.

Descomposición:
    precio(semana, escenario) = nivel_estacional(semana) × factor_negocio(potencial)
                                [× escasez, solo en 'desfavorable']

donde nivel_estacional(semana) = perfil_relativo(semana) × nivel_reciente

Escenarios:
  - estandar     : potencial productivo medio histórico de cada semana.
  - favorable    : condiciones favorables -> más oferta -> precio bajo.
  - desfavorable : condiciones desfavorables -> escasez -> precio alto.

Integración NiFi:
  QueryDataestandarTable → ConvertAvroToJSON → ExecuteStreamCommand → PutDataestandarRecord

  - Entrada : JSON por stdin  (salida de ConvertAvroToJSON)
  - Salida  : JSON array por stdout → PutDataestandarRecord lo inserta en PostgreSQL
================================================================================
"""

import json
import logging
import sys
import warnings
from datetime import datetime

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

logging.basicConfig(
    stream=sys.stderr,                                      # ← stderr para no contaminar stdout
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("cucumber-forecast")

# ------------------------------------------------------------------------------
# Configuración
# ------------------------------------------------------------------------------
SOURCE_TABLE = "weekly_market_analysis"
TARGET_TABLE = "weekly_market_predictions"

# Producto / variedad a predecir (pepino, según el CSV)
PRODUCT_ID = 3
VARIETY_ID = 66

# Año a predecir = año actual
TARGET_YEAR = datetime.now().year

# Fallback a CSV si no hay conexión a la BD (opcional)
CSV_FALLBACK = "weekly_market_analysis_202607091237.csv"

# Nº de semanas del calendario (usamos 52 como estándar)
N_WEEKS = 52

# --- Anclaje de tendencia a años recientes ---
# Nº de años recientes usados para fijar el NIVEL de precios de la predicción.
TREND_RECENT_YEARS = 3

# --- Reglas de negocio explícitas para los escenarios ---
# Ajuste de precio (multiplicador) según el potencial productivo (nivel 1-5).
# Interpretación económica: más potencial => más oferta => precio a la baja.
#   nivel 5 (muy alto)  -> -15%   |  nivel 2 (bajo)      -> +12%
#   nivel 4 (alto)      -> -8%    |  nivel 1 (muy bajo)  -> +22%
#   nivel 3 (medio)     ->  0%  (referencia)
# Ajusta estos valores según el criterio de negocio.
BUSINESS_RULES = {
    5: 0.85,   # Muy alto  -> -15 %
    4: 0.92,   # Alto      ->  -8 %
    3: 1.00,   # Medio     ->   0 %  (referencia)
    2: 1.12,   # Bajo      -> +12 %
    1: 1.22,   # Muy bajo  -> +22 %
    0: 1.00,   # Sin datos ->   0 %  (neutro)
}

# --- Factor de escasez ASIMÉTRICO para el escenario "desfavorable" ---
# El business_factor está topado en 1.22 (potencial nivel 1). Cuando la
# climatología del escenario estándar ya está en ese nivel, el peor caso no
# tiene margen para empeorar y colapsa sobre el estándar (idénticos en >30
# semanas). Este multiplicador extra actúa POR ENCIMA del business_factor,
# garantizando que el "desfavorable" SIEMPRE se separe del estándar.
#
# Es intencionadamente ASIMÉTRICO respecto al "favorable": su magnitud es un
# parámetro independiente (aquí +12%) y no tiene por qué igualar el descuento
# del favorable (-15%). Ajusta este valor según el criterio de negocio.
WORST_SCARCITY_EXTRA = 1.12   # +12 % adicional en el peor caso

# Banda de incertidumbre proporcional (se calibra con dispersión histórica)
CV_MIN, CV_MAX = 0.05, 0.60


# ==============================================================================
# 1. ENTRADA: lectura de JSON desde stdin
# ==============================================================================

def load_data() -> pd.DataFrame:
    """
    Lee el JSON emitido por ConvertAvroToJSON desde stdin.
    Acepta tanto array JSON como JSON Lines.
    """
    raw = sys.stdin.read().strip()
    if not raw:
        log.error("stdin vacío: no se recibieron datos desde NiFi.")
        sys.exit(1)

    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
    except json.JSONDecodeError:
        try:
            data = [json.loads(line) for line in raw.splitlines() if line.strip()]
        except json.JSONDecodeError as exc:
            log.error("No se pudo parsear el JSON recibido: %s", exc)
            sys.exit(1)

    df = pd.DataFrame(data)
    df.columns = [c.lower() for c in df.columns]

    # Descartar columnas de gestión que no forman parte del modelo
    df = df.drop(columns=[c for c in ("id", "loaded_at") if c in df.columns])

    # Filtrar producto/variedad objetivo
    df = df[
        (df["product_id"].astype(int) == PRODUCT_ID) &
        (df["variety_id"].astype(int) == VARIETY_ID)
    ]

    log.info("Datos recibidos desde NiFi: %d filas.", len(df))
    return df


# ==============================================================================
# 2. LIMPIEZA Y AGREGACIÓN
# ==============================================================================
def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    """Tipa columnas, filtra outliers, agrega semanas duplicadas y ordena."""
    numeric_cols = [
        "min_price", "max_price", "avg_price", "total_weight",
        "min_temp", "max_temp", "avg_temp",
        "min_solar", "max_solar", "avg_solar",
        "min_humidity", "max_humidity", "avg_humidity",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # --- Filtro de outliers de precio (red de seguridad) ---
    # El pepino histórico se mueve en ~0.4-3.5 €/kg. Precios fuera de rango
    # (p.ej. avg_price=4.69 con max=8.64 en 2020 sem 35) son errores de origen
    # que contaminan el perfil estacional. Se descartan.
    PRICE_MIN, PRICE_MAX = 0.2, 4.0
    outliers = df[(df["avg_price"] < PRICE_MIN) | (df["avg_price"] > PRICE_MAX)]
    if not outliers.empty:
        log.warning(
            "Descartadas %d filas con avg_price fuera de [%.1f, %.1f] €/kg "
            "(posibles errores): %s",
            len(outliers), PRICE_MIN, PRICE_MAX,
            list(zip(outliers["year"], outliers["week"])),
        )
    df = df[df["avg_price"].isna() | df["avg_price"].between(PRICE_MIN, PRICE_MAX)]

    # Descartar incoherencias max_price >> avg_price (ratio absurdo)
    ratio = df["max_price"] / df["avg_price"]
    df = df[ratio.isna() | (ratio <= 3.0)]

    # Descartar la semana 0 (no existe en el calendario ISO)
    df = df[df["week"] >= 1]

    agg = {
        "avg_price":    "mean",
        "min_price":    "min",
        "max_price":    "max",
        "total_weight": "sum",
        "avg_temp":     "mean",
        "min_temp":     "min",
        "max_temp":     "max",
        "avg_solar":    "mean",
        "min_solar":    "min",
        "max_solar":    "max",
        "avg_humidity": "mean",
        "min_humidity": "min",
        "max_humidity": "max",
    }
    df = (
        df.groupby(["year", "week"], as_index=False)
          .agg(agg)
          .sort_values(["year", "week"])
          .reset_index(drop=True)
    )

    # Normalizar semana 53 -> 52 (calendario de 52 semanas)
    df.loc[df["week"] > N_WEEKS, "week"] = N_WEEKS

    # total_weight = 0 tras el sum de solo-NaN -> volver a NaN
    df.loc[df["total_weight"] == 0, "total_weight"] = np.nan
    return df


# ==============================================================================
# 3. CLASIFICACIÓN DEL POTENCIAL PRODUCTIVO (ESCENARIOS 1-5)
# ==============================================================================
def _score_par(par: float) -> float:
    if pd.isna(par):
        return np.nan
    if 120 <= par <= 160:
        return 5
    if 100 <= par <= 220:
        return 4
    if 80 <= par < 100:
        return 3
    if 60 <= par < 80:
        return 2
    return 1


def _score_temp(t: float) -> float:
    if pd.isna(t):
        return np.nan
    if 21 <= t <= 24:
        return 5
    if 18 <= t <= 27:
        return 4
    if (15 <= t < 18) or (27 < t <= 30):
        return 3
    if (10 <= t < 15) or (30 < t <= 35):
        return 2
    return 1


def _score_hr(hr: float) -> float:
    if pd.isna(hr):
        return np.nan
    if 70 <= hr <= 85:
        return 5
    if 60 <= hr <= 85:
        return 4
    if (50 <= hr < 60) or (85 < hr <= 90):
        return 3
    if (40 <= hr < 50) or (90 < hr <= 95):
        return 2
    return 1


def add_productive_potential(df: pd.DataFrame) -> pd.DataFrame:
    """Añade puntuación por factor, potencial global (factor limitante) y label."""
    df = df.copy()
    df["score_par"]  = df["avg_solar"].apply(_score_par)
    df["score_temp"] = df["avg_temp"].apply(_score_temp)
    df["score_hr"]   = df["avg_humidity"].apply(_score_hr)

    scores = df[["score_par", "score_temp", "score_hr"]]
    df["potential_level"] = scores.min(axis=1).fillna(0).astype(int)
    df["potential_score"] = scores.mean(axis=1)

    labels = {
        5: "Muy alto", 4: "Alto", 3: "Medio",
        2: "Bajo", 1: "Muy bajo", 0: "Sin datos",
    }
    df["potential_label"] = df["potential_level"].map(labels)
    return df


# ==============================================================================
# 4. estandar ESTACIONAL con PERFIL RELATIVO INTRA-ANUAL
# ==============================================================================
def _circular_smooth(series: pd.Series, window: int = 5) -> pd.Series:
    """Media móvil circular (la semana 52 es contigua a la 1)."""
    n = len(series)
    ext = pd.concat([series, series, series], ignore_index=True)
    smoothed = ext.rolling(window, center=True, min_periods=1).mean()
    return smoothed.iloc[n:2 * n].reset_index(drop=True)


def build_seasonal_profile(hist: pd.DataFrame) -> pd.Series:
    """
    Perfil estacional RELATIVO (adimensional, media ~1).

    Para cada año, se divide el precio semanal por la media anual de ese año.
    Esto elimina el efecto de nivel/inflación y deja solo la FORMA estacional.
    Luego se toma la mediana entre años por semana. Así el 'verano barato'
    aparece aunque tenga pocas observaciones.

    Devuelve una Serie indexada por week (1..N_WEEKS) con media ≈ 1.
    """
    d = hist.dropna(subset=["avg_price"]).copy()

    # Precio relativo dentro de cada año
    year_mean = d.groupby("year")["avg_price"].transform("mean")
    d["rel_price"] = d["avg_price"] / year_mean

    # Mediana del precio relativo por semana (robusta)
    profile = d.groupby("week")["rel_price"].median()
    profile = profile.reindex(range(1, N_WEEKS + 1))
    profile = (
        profile.interpolate(method="linear", limit_direction="both")
               .bfill()
               .ffill()
    )
    # Suavizado circular
    profile = pd.Series(
        _circular_smooth(profile.reset_index(drop=True), window=5).values,
        index=range(1, N_WEEKS + 1),
        name="seasonal_profile",
    )
    # Renormalizar para que la media anual del perfil sea exactamente 1
    profile = profile / profile.mean()

    log.info(
        "Perfil estacional relativo construido "
        "(mín=%.2f sem %d [más barato], máx=%.2f sem %d [más caro]).",
        profile.min(), int(profile.idxmin()),
        profile.max(), int(profile.idxmax()),
    )
    return profile


# ==============================================================================
# 5. NIVEL DE PRECIOS anclado a AÑOS RECIENTES
# ==============================================================================
def estimate_recent_level(hist: pd.DataFrame, target_year: int) -> float:
    """
    Nivel de precios (€/kg) esperado para target_year, anclado a años recientes
    SIN inflar por extrapolación.

      - Se usa la MEDIANA de los últimos años recientes (robusta a años atípicos).
      - La extrapolación de tendencia queda DESACTIVADA por defecto (más estable).
    """
    USE_TREND_EXTRAPOLATION = False  # <- clave: sin extrapolar por defecto

    yearly = hist.groupby("year")["avg_price"].mean().dropna()
    if yearly.empty:
        return float(hist["avg_price"].mean())

    recent_years = sorted(yearly.index)[-TREND_RECENT_YEARS:]
    recent = yearly.loc[recent_years]

    if USE_TREND_EXTRAPOLATION and len(recent) >= 2:
        yrs = np.array(recent.index, dtype=float)
        vals = recent.values.astype(float)
        slope, intercept = np.polyfit(yrs, vals, 1)
        projected = slope * target_year + intercept
        level = float(np.clip(projected, recent.min(), recent.max() * 1.05))
    else:
        level = float(recent.median())

    log.info(
        "Nivel de precios reciente (mediana de %s) -> %.3f €/kg para %d "
        "(medias anuales: %s).",
        recent_years, level, target_year,
        {int(y): round(v, 2) for y, v in recent.items()},
    )
    return level


def build_seasonal_estandar(profile: pd.Series, level: float) -> pd.Series:
    """
    estandar estacional en €/kg = perfil_relativo × nivel_reciente.
    (perfil tiene media 1, así que el nivel fija la escala absoluta).
    """
    estandar = (profile * level).rename("seasonal_estandar")
    log.info(
        "estandar estacional en €/kg (mín=%.2f, máx=%.2f, media=%.2f).",
        estandar.min(), estandar.max(), estandar.mean(),
    )
    return estandar


# ==============================================================================
# 6. BANDAS DE INCERTIDUMBRE (dispersión histórica del precio relativo)
# ==============================================================================
def build_uncertainty(hist: pd.DataFrame) -> pd.Series:
    """
    Desviación típica del precio relativo (precio / media anual) por semana,
    usada para bandas proporcionales. Indexada por week.
    """
    d = hist.dropna(subset=["avg_price"]).copy()
    year_mean = d.groupby("year")["avg_price"].transform("mean")
    d["rel_price"] = d["avg_price"] / year_mean

    cv = d.groupby("week")["rel_price"].std()
    cv = cv.reindex(range(1, N_WEEKS + 1)).interpolate(
        limit_direction="both"
    ).fillna(d["rel_price"].std())
    cv = pd.Series(
        _circular_smooth(cv.reset_index(drop=True), window=5).values,
        index=range(1, N_WEEKS + 1),
        name="cv",
    )
    return cv.clip(lower=CV_MIN, upper=CV_MAX)


# ==============================================================================
# 7. METEO POR ESCENARIO (estandar / favorable / desfavorable)
# ==============================================================================
def _pull_to(series: pd.Series, target: float, strength: float = 0.9) -> pd.Series:
    """Acerca cada valor hacia 'target' una fracción 'strength' (0-1)."""
    return series + (target - series) * strength


def build_scenario_scores(hist: pd.DataFrame, year: int) -> dict:
    """
    Construye el potencial semanal de cada escenario a partir de la meteo
    histórica. Devuelve dict[str -> DataFrame] con meteo + scores.
    """
    weeks = list(range(1, N_WEEKS + 1))
    meteo_cols = ["avg_temp", "avg_solar", "avg_humidity"]

    grp = hist.groupby("week")[meteo_cols]
    p50 = grp.median().reindex(weeks).interpolate(limit_direction="both").bfill().ffill()
    p10 = grp.quantile(0.10).reindex(weeks).interpolate(limit_direction="both").bfill().ffill()
    p90 = grp.quantile(0.90).reindex(weeks).interpolate(limit_direction="both").bfill().ffill()

    # estandar: climatología (mediana)
    estandar = p50.copy()

    # favorable: meteo desplazada al óptimo agronómico (PAR 120-160, T 21-24, HR 70-85)
    favorable = p50.copy()
    favorable["avg_temp"] = favorable["avg_temp"].where(
        favorable["avg_temp"].between(21, 24), _pull_to(favorable["avg_temp"], 22.5)
    )
    favorable["avg_solar"]    = _pull_to(favorable["avg_solar"], 140.0)
    favorable["avg_humidity"] = _pull_to(favorable["avg_humidity"], 77.0)

    # desfavorable: meteo desplazada a lo adverso
    desfavorable = p50.copy()
    summer = pd.Series(weeks, index=weeks).between(20, 39)
    desfavorable["avg_temp"] = np.where(summer.values,
                                        p90["avg_temp"].values,
                                        p10["avg_temp"].values)
    desfavorable["avg_solar"]    = p10["avg_solar"].values
    desfavorable["avg_humidity"] = p90["avg_humidity"].values

    result = {}
    for name, frame in [("estandar", estandar),
                        ("favorable", favorable),
                        ("desfavorable", desfavorable)]:
        f = frame.reset_index()
        f = f.rename(columns={f.columns[0]: "week"})
        f = add_productive_potential(f)
        result[name] = f
    return result


# ==============================================================================
# 8. PREDICCIÓN POR REGLAS DE NEGOCIO
# ==============================================================================
def business_factor(level: int) -> float:
    """Multiplicador de precio según el nivel de potencial (reglas explícitas)."""
    return BUSINESS_RULES.get(int(level), 1.0)


def predict_scenario(scenario_df: pd.DataFrame, seasonal_estandar: pd.Series,
                     cv: pd.Series, year: int, scenario_name: str) -> pd.DataFrame:
    """
    precio = estandar_estacional(semana) × factor_negocio(potencial) [× escasez].

    Correcciones incorporadas:
      (A) seasonal_estandar: se mapea explícitamente a cada fila y se conserva
          en la salida para trazabilidad (antes salía vacío en la tabla).
      (B) escasez asimétrica: SOLO en el escenario 'desfavorable' se aplica
          WORST_SCARCITY_EXTRA por encima del business_factor, evitando que el
          peor caso colapse sobre el estándar cuando ambos están en potencial 1.
    """
    out = scenario_df.copy()

    # (A) Base estacional mapeada a la fila (clave para no perder trazabilidad)
    out["seasonal_estandar"] = out["week"].map(seasonal_estandar)

    # Factor de negocio según el nivel de potencial (reglas explícitas)
    out["business_f"] = out["potential_level"].apply(business_factor)

    # (B) Factor de escasez: 1.0 salvo en el peor caso, donde aplica el extra
    if scenario_name == "desfavorable":
        out["scarcity_f"] = WORST_SCARCITY_EXTRA
    else:
        out["scarcity_f"] = 1.0

    # Precio central = base × negocio × escasez
    out["predicted_price"] = (
        out["seasonal_estandar"] * out["business_f"] * out["scarcity_f"]
    ).clip(lower=0.1)

    # Bandas ± (z * CV) con z≈1.28 (~P10/P90)
    z = 1.2816
    band = out["week"].map(cv).fillna(cv.mean()) * z
    out["price_low"]  = (out["predicted_price"] * (1 - band)).clip(lower=0.1)
    out["price_high"] =  out["predicted_price"] * (1 + band)

    out["year"] = year
    out["product_id"] = PRODUCT_ID
    out["variety_id"] = VARIETY_ID
    out["scenario"] = scenario_name

    # Coherencia low <= central <= high
    out["price_low"]  = out[["price_low", "predicted_price"]].min(axis=1)
    out["price_high"] = out[["price_high", "predicted_price"]].max(axis=1)
    return out


def enforce_scenario_order(all_df: pd.DataFrame, cv: pd.Series) -> pd.DataFrame:
    """
    Garantiza coherencia económica por semana: favorable <= estandar <= desfavorable.

    Con el factor de escasez el orden ya suele cumplirse, pero lo forzamos por
    robustez. IMPORTANTE: tras reordenar los precios centrales, se RECALCULAN las
    bandas alrededor del nuevo central (antes quedaban aplastadas).
    """
    order = ["favorable", "estandar", "desfavorable"]
    pivot = all_df.pivot_table(
        index="week", columns="scenario", values="predicted_price"
    )
    if not set(order).issubset(pivot.columns):
        return all_df

    # Reordenar los tres precios centrales de menor a mayor por semana
    ordered = np.sort(pivot[order].values, axis=1)
    pivot["favorable"]    = ordered[:, 0]
    pivot["estandar"]     = ordered[:, 1]
    pivot["desfavorable"] = ordered[:, 2]

    remap = pivot.stack().rename("predicted_price").reset_index()
    all_df = all_df.drop(columns=["predicted_price"]).merge(
        remap, on=["week", "scenario"], how="left"
    )

    # Recalcular bandas alrededor del nuevo central (evita bandas aplastadas)
    z = 1.2816
    band = all_df["week"].map(cv).fillna(cv.mean()) * z
    all_df["price_low"]  = (all_df["predicted_price"] * (1 - band)).clip(lower=0.1)
    all_df["price_high"] =  all_df["predicted_price"] * (1 + band)
    all_df["price_low"]  = all_df[["price_low", "predicted_price"]].min(axis=1)
    all_df["price_high"] = all_df[["price_high", "predicted_price"]].max(axis=1)
    return all_df


# ==============================================================================
# 9. VALIDACIÓN (backtest del último año disponible)
# ==============================================================================
def backtest_last_year(hist: pd.DataFrame) -> None:
    """
    Backtest honesto: entrena con años < último y predice el central (estandar)
    del último año, comparando con el precio real. Informa MAE/MAPE.

    NOTA: si el último año tiene pocas semanas con dato (p.ej. solo invierno),
    el MAPE NO valida el resto del año. Se informa el nº de semanas usadas.
    """
    years = sorted(hist["year"].unique())
    if len(years) < 3:
        return
    test_year = years[-1]
    train = hist[hist["year"] < test_year].copy()
    actual = hist[hist["year"] == test_year].copy()
    if train.empty or actual.empty:
        return

    profile = build_seasonal_profile(train)
    level = estimate_recent_level(train, test_year)
    seasonal_estandar = build_seasonal_estandar(profile, level)

    a = add_productive_potential(actual)
    a["seasonal_estandar"] = a["week"].map(seasonal_estandar)
    a["business_f"] = a["potential_level"].apply(business_factor)
    a["pred"] = (a["seasonal_estandar"] * a["business_f"]).clip(lower=0.1)

    d = a.dropna(subset=["avg_price", "pred"])
    if d.empty:
        return
    mae = (d["avg_price"] - d["pred"]).abs().mean()
    mape = ((d["avg_price"] - d["pred"]).abs() / d["avg_price"]).mean() * 100
    log.info(
        "Backtest %d -> MAE=%.3f €/kg | MAPE=%.1f%% (n=%d semanas). %s",
        test_year, mae, mape, len(d),
        "AVISO: pocas semanas, no valida todo el año." if len(d) < 20 else "",
    )


# ==============================================================================
# 10. SALIDA: serialización JSON a stdout
# ==============================================================================

def _safe(v):
    """Convierte numpy/pandas scalars a tipos nativos Python para json.dumps."""
    if pd.isna(v):                    return None
    if isinstance(v, (np.integer,)):  return int(v)
    if isinstance(v, (np.floating,)): return round(float(v), 4)
    return v


def write_output(result: pd.DataFrame, model_name: str) -> None:
    """
    Serializa el DataFrame de predicciones como JSON array a stdout.
    NiFi captura este stdout como contenido del FlowFile para PutDataestandarRecord.
    """
    output_cols = [
        "product_id", "variety_id", "year", "week", "scenario",
        "predicted_price", "price_low", "price_high",
        "seasonal_estandar", "business_f",
        "potential_level", "potential_label",
        "score_par", "score_temp", "score_hr",
        "avg_temp", "avg_solar", "avg_humidity",
    ]

    records = []
    for r in result[output_cols].itertuples(index=False):
        rec = {col: _safe(getattr(r, col)) for col in output_cols}
        rec["seasonal_base"]   = rec.pop("seasonal_estandar")  # nombre en la tabla
        rec["business_factor"] = rec.pop("business_f")         # nombre en la tabla
        rec["model_name"]      = model_name
        records.append(rec)

    sys.stdout.write(json.dumps(records, ensure_ascii=False))
    sys.stdout.flush()
    log.info("%d registros escritos en stdout para PutDataestandarRecord.", len(records))


# ==============================================================================
# 11. FLUJO PRINCIPAL
# ==============================================================================

def main() -> None:
    log.info("=== Predicción ESTACIONAL v2 — modo NiFi — año %d ===", TARGET_YEAR)

    # 1) Entrada desde NiFi (stdin JSON)
    raw  = load_data()
    hist = clean_data(raw)
    hist = add_productive_potential(hist)

    # 2) Componentes del modelo
    profile           = build_seasonal_profile(hist)
    level             = estimate_recent_level(hist, TARGET_YEAR)
    seasonal_estandar = build_seasonal_estandar(profile, level)
    cv                = build_uncertainty(hist)

    # 3) Backtest (log informativo)
    backtest_last_year(hist)

    # 4) Predicción por escenario
    scenarios = build_scenario_scores(hist, TARGET_YEAR)
    all_preds = [
        predict_scenario(sdf, seasonal_estandar, cv, TARGET_YEAR, name)
        for name, sdf in scenarios.items()
    ]
    result = pd.concat(all_preds, ignore_index=True)
    result = enforce_scenario_order(result, cv)          # ← ahora pasa 'cv'

    # 5) Resumen por stderr (no contamina el FlowFile)
    for name in ["favorable", "estandar", "desfavorable"]:
        sub = result[result["scenario"] == name]
        log.info("Escenario '%-12s' -> media %.2f €/kg | rango %.2f–%.2f",
                 name, sub["predicted_price"].mean(),
                 sub["predicted_price"].min(), sub["predicted_price"].max())

    # Control: verificar que desfavorable ya no colapsa sobre estandar
    piv = result.pivot_table(index="week", columns="scenario",
                             values="predicted_price")
    if {"estandar", "desfavorable"}.issubset(piv.columns):
        iguales = int((piv["estandar"] == piv["desfavorable"]).sum())
        sep_media = (piv["desfavorable"] - piv["estandar"]).mean()
        log.info(
            "Control desfavorable: %d semanas idénticas al estándar "
            "(esperado 0) | separación media = %.3f €/kg.",
            iguales, sep_media,
        )

    # 6) Salida a NiFi (stdout JSON)
    write_output(result, model_name="SeasonalRules_v2")

    log.info("Proceso finalizado. %d filas (3 escenarios × %d semanas).",
             len(result), N_WEEKS)
    sys.exit(0)


if __name__ == "__main__":
    main()