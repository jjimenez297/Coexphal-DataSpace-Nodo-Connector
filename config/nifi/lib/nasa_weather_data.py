import requests
import json
import sys
from datetime import datetime, timedelta
from collections import defaultdict

# Definir las ubicaciones a consultar
locations = [
    {'name': 'Campohermoso',      'latitude': 36.748834, 'longitude': -3.020362},
    {'name': 'Agadir',    'latitude': 30.420516, 'longitude': -9.583853},
    {'name': 'Rotterdam', 'latitude': 51.924442, 'longitude':  4.47775 },
    {'name': 'La Mojonera',      'latitude': 36.77,     'longitude': -2.71    }
]

# Calcular fechas dinámicamente: últimos 10 años desde hoy
today          = datetime.now()
end_date_obj   = today
start_date_obj = today - timedelta(days=365 * 10)

start_date = start_date_obj.strftime("%Y%m%d")
end_date   = end_date_obj.strftime("%Y%m%d")

# Factor de conversión: MJ/m²/hora → W/m²
MJ_TO_WM2 = 1_000_000 / 3_600  # = 277.78

# Endpoints
base_url_hourly = "https://power.larc.nasa.gov/api/temporal/hourly/point"
base_url_daily  = "https://power.larc.nasa.gov/api/temporal/daily/point"

all_records   = []
error_message = None

try:
    for loc in locations:
        params_base = {
            "start":     start_date,
            "end":       end_date,
            "latitude":  loc['latitude'],
            "longitude": loc['longitude'],
            "community": "ag",
            "format":    "json",
            "units":     "metric",
            "header":    "true"
        }

        # --- Radiación horaria (para promedio diario en W/m²) ---
        params_hourly = {**params_base, "parameters": "ALLSKY_SFC_PAR_TOT"}
        response_hourly = requests.get(base_url_hourly, params=params_hourly, timeout=120)

        # --- Temperatura y humedad diarias ---
        params_daily = {**params_base, "parameters": "T2M,RH2M"}
        response_daily = requests.get(base_url_daily, params=params_daily, timeout=30)

        if response_hourly.status_code == 200 and response_daily.status_code == 200:

            hourly_data = response_hourly.json()['properties']['parameter']['ALLSKY_SFC_PAR_TOT']
            daily_data  = response_daily.json()['properties']['parameter']
            t2m_data    = daily_data['T2M']
            rh2m_data   = daily_data['RH2M']

            # Convertir MJ/m²/hora → W/m² y promediar solo horas de luz (par > 0)
            daily_par_values = defaultdict(list)
            for hour_key, par_val in hourly_data.items():
                date_str = hour_key[:8]
                if par_val is not None and par_val > 0:
                    par_wm2 = par_val * MJ_TO_WM2
                    daily_par_values[date_str].append(par_wm2)

            daily_par_avg = {
                date_str: round(sum(values) / len(values), 2)
                for date_str, values in daily_par_values.items()
            }

            for date_str in sorted(t2m_data.keys()):
                date_obj       = datetime.strptime(date_str, '%Y%m%d')
                formatted_date = date_obj.strftime('%Y-%m-%d')

                all_records.append({
                    'date':      formatted_date,
                    'location':  loc['name'],
                    'latitude':  loc['latitude'],
                    'longitude': loc['longitude'],
                    'solar':     daily_par_avg.get(date_str, None),
                    'temp':      t2m_data[date_str],
                    'humidity':  rh2m_data[date_str]
                })

        else:
            errors = []
            if response_hourly.status_code != 200:
                errors.append(f"Hourly API error {response_hourly.status_code} for {loc['name']}")
            if response_daily.status_code != 200:
                errors.append(f"Daily API error {response_daily.status_code} for {loc['name']}")
            error_message = " | ".join(errors)
            print(error_message, file=sys.stderr)

except requests.exceptions.Timeout:
    error_message = "Error: Timeout al conectar con la NASA API"
    print(error_message, file=sys.stderr)
except requests.exceptions.RequestException as e:
    error_message = f"Error en la petición a NASA API: {str(e)}"
    print(error_message, file=sys.stderr)
except Exception as e:
    error_message = f"Error inesperado: {str(e)}"
    print(error_message, file=sys.stderr)

# --- Escribir salida en stdout para NiFi (ExecuteStreamCommand) ---
if error_message:
    sys.exit(1)  # NiFi enrutará el FlowFile a 'failure' si el exit code != 0

sys.stdout.write(json.dumps(all_records, ensure_ascii=False))
sys.stdout.flush()