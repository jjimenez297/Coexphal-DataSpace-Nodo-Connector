import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests

# Definir las ubicaciones a consultar
locations = [
    {'name': 'Campohermoso', 'latitude': 36.748834, 'longitude': -3.020362},
    {'name': 'Agadir', 'latitude': 30.420516, 'longitude': -9.583853},
    {'name': 'Rotterdam', 'latitude': 51.924442, 'longitude': 4.47775},
    {'name': 'La Mojonera', 'latitude': 36.77, 'longitude': -2.71}
]

# Consultar hasta una semana de margen para usar días completos.
end_date = datetime.now(timezone.utc).date() - timedelta(days=7)
retention_start = end_date - timedelta(days=365 * 10)

# NASA POWER usa -999 como valor ausente.
NASA_FILL_VALUE = -999
# Factor de conversión: MJ/m² a kWh/m².
MJ_TO_KWHM2 = 1 / 3.6
base_url_hourly = "https://power.larc.nasa.gov/api/temporal/hourly/point"

all_records = []
error_message = None


def valid(value):
    return isinstance(value, (int, float)) and value != NASA_FILL_VALUE


def parse_date(value):
    if value is None or value == "":
        return None

    value_text = str(value)
    if value_text.isdigit():
        if len(value_text) == 8:
            return datetime.strptime(value_text, "%Y%m%d").date()
        return datetime.fromtimestamp(int(value_text) / 1000, timezone.utc).date()

    try:
        return date.fromisoformat(value_text)
    except ValueError:
        parsed = datetime.fromisoformat(value_text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.date()


def average(values):
    return round(sum(values) / len(values), 2) if values else None


try:
    # El watermark llega como JSON por stdin, con una fila por ubicación.
    watermark_text = sys.stdin.read().strip()
    watermark_rows = json.loads(watermark_text) if watermark_text else []
    latest_by_location = {
        row["location"]: parse_date(row.get("last_date"))
        for row in watermark_rows
    }

    for loc in locations:
        latest = latest_by_location.get(loc["name"])
        location_start = max(
            retention_start,
            latest + timedelta(days=1) if latest else retention_start
        )
        if location_start > end_date:
            continue

        params = {
            "start": location_start.strftime("%Y%m%d"),
            "end": end_date.strftime("%Y%m%d"),
            "latitude": loc['latitude'],
            "longitude": loc['longitude'],
            "community": "ag",
            "format": "json",
            "units": "metric",
            "header": "true",
            "parameters": "ALLSKY_SFC_PAR_TOT,T2M,RH2M"
        }

        response = requests.get(base_url_hourly, params=params, timeout=120)
        if response.status_code != 200:
            error_message = f"Hourly API error {response.status_code} for {loc['name']}"
            print(error_message, file=sys.stderr)
            continue

        parameter_data = response.json()['properties']['parameter']
        par_data = parameter_data['ALLSKY_SFC_PAR_TOT']
        t2m_data = parameter_data['T2M']
        rh2m_data = parameter_data['RH2M']

        daily_data = defaultdict(lambda: {
            'hours': set(),
            'solar': [],
            'temp': [],
            'humidity': []
        })

        hour_keys = set(par_data) | set(t2m_data) | set(rh2m_data)
        for hour_key in hour_keys:
            hour_date = datetime.strptime(hour_key, '%Y%m%d%H').date()
            if latest and hour_date <= latest:
                continue

            day = daily_data[hour_date]
            day['hours'].add(hour_key)

            par_value = par_data.get(hour_key)
            if valid(par_value):
                day['solar'].append(par_value * MJ_TO_KWHM2)

            temp_value = t2m_data.get(hour_key)
            if valid(temp_value):
                day['temp'].append(temp_value)

            humidity_value = rh2m_data.get(hour_key)
            if valid(humidity_value):
                day['humidity'].append(humidity_value)

        for day in sorted(daily_data):
            values = daily_data[day]
            all_records.append({
                'date': day.isoformat(),
                'location': loc['name'],
                'latitude': loc['latitude'],
                'longitude': loc['longitude'],
                'solar_daily': round(sum(values['solar']), 2) if values['solar'] else None,
                'temp_avg': average(values['temp']),
                'temp_min': min(values['temp']) if values['temp'] else None,
                'temp_max': max(values['temp']) if values['temp'] else None,
                'humidity_avg': average(values['humidity']),
                'humidity_min': min(values['humidity']) if values['humidity'] else None,
                'humidity_max': max(values['humidity']) if values['humidity'] else None,
                'hours_count': len(values['hours'])
            })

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
    sys.exit(1)

sys.stdout.write(json.dumps(all_records, ensure_ascii=False))
sys.stdout.flush()
