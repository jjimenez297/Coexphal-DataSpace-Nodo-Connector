import requests
import json
import sys
from datetime import datetime, timedelta, timezone

# Definir las ubicaciones a consultar
locations = [
    {'name': 'Campohermoso',      'latitude': 36.748834, 'longitude': -3.020362},
    {'name': 'Agadir',    'latitude': 30.420516, 'longitude': -9.583853},
    {'name': 'Rotterdam', 'latitude': 51.924442, 'longitude':  4.47775 },
    {'name': 'La Mojonera',      'latitude': 36.77,     'longitude': -2.71    }
]

# Consultar hasta una semana de margen (últimos 10 años).
end_date = datetime.now() - timedelta(days=7)

# Factor de conversión: MJ/m²/hora → kWh/m²
MJ_TO_KWHM2 = 1 / 3.6

# NASA POWER usa -999 como valor ausente
NASA_FILL_VALUE = -999

# Endpoint
base_url_hourly = "https://power.larc.nasa.gov/api/temporal/hourly/point"

all_records   = []
error_message = None


def valid(value):
    return value is not None and value != NASA_FILL_VALUE


def parse_datetime(value):
    if value is None or value == "":
        return None

    value_text = str(value)
    # NiFi puede serializar los timestamps como milisegundos Unix.
    if value_text.isdigit():
        return datetime.fromtimestamp(int(value_text) / 1000, timezone.utc).replace(tzinfo=None)

    parsed = datetime.fromisoformat(value_text.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


try:
    # El watermark llega como JSON por stdin, con una fila por ubicación.
    watermark_text = sys.stdin.read().strip()
    watermark_rows = json.loads(watermark_text) if watermark_text else []
    latest_by_location = {
        row["location"]: parse_datetime(row.get("last_datetime"))
        for row in watermark_rows
    }

    for loc in locations:
        retention_start = end_date - timedelta(days=365 * 10)
        latest = latest_by_location.get(loc["name"])
        location_start = max(retention_start, latest) if latest else retention_start

        params = {
            "start":      location_start.strftime("%Y%m%d"),
            "end":        end_date.strftime("%Y%m%d"),
            "latitude":   loc['latitude'],
            "longitude":  loc['longitude'],
            "community":  "ag",
            "format":     "json",
            "units":      "metric",
            "header":     "true",
            "parameters": "ALLSKY_SFC_PAR_TOT,T2M,RH2M"
        }

        response = requests.get(base_url_hourly, params=params, timeout=120)

        if response.status_code == 200:

            parameter_data = response.json()['properties']['parameter']
            par_data       = parameter_data['ALLSKY_SFC_PAR_TOT']
            t2m_data       = parameter_data['T2M']
            rh2m_data      = parameter_data['RH2M']

            for hour_key in sorted(t2m_data.keys()):
                # hour_key tiene formato YYYYMMDDHH
                hour_obj = datetime.strptime(hour_key, '%Y%m%d%H')
                if latest and hour_obj <= latest:
                    continue

                par_val = par_data.get(hour_key)
                solar   = round(par_val * MJ_TO_KWHM2, 2) if valid(par_val) else None

                temp     = t2m_data[hour_key]
                humidity = rh2m_data.get(hour_key)

                all_records.append({
                    'datetime':  hour_obj.strftime('%Y-%m-%d %H:%M:%S'),
                    'location':  loc['name'],
                    'latitude':  loc['latitude'],
                    'longitude': loc['longitude'],
                    'solar':     solar,
                    'temp':      temp if valid(temp) else None,
                    'humidity':  humidity if valid(humidity) else None
                })

        else:
            error_message = f"Hourly API error {response.status_code} for {loc['name']}"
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
