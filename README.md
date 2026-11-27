# Guía de Despliegue — Data Connector Stack

Este documento describe los pasos necesarios para desplegar el entorno en una máquina nueva, a partir del paquete `.zip` y las credenciales AWS proporcionadas.

---

## 1. Requisitos previos

- Docker y Docker Compose instalados en la máquina.
- Credenciales de AWS (Access Key ID y Secret Access Key) proporcionadas por Seidor, que se consultan en AWS Secrets Manager (apartado 3.2). Solo sirven para descargar las imágenes del conector: no hace falta crear ningún usuario ni ninguna clave en AWS.

---

## 2. Configuración del archivo de entorno

Dentro del paquete encontrará un archivo llamado `env-template`. Siga estos pasos para configurar el entorno:

1. **Renombrar el archivo:** Cree una copia de `env-template` y llámela `.env`.
```bash
cp env-template .env
```

2. **Revisar el entorno:** el archivo viene preparado para PRO (`ENVIRONMENT=pro`, `AWS_ACCOUNT_ID=465594327292` y `DATASPACE_SERVICE_URL=https://api.datocolor.es`). Solo si despliega contra DEV, cambie los tres valores a `dev`, `313060311180` y `https://api.dev.datocolor.es`.

3. **Establecer contraseñas:** Abra el archivo `.env` y defina los valores para las siguientes variables:

```env
# Autenticatión Connector
JWT_SECRET=
VAULT_ENCRYPTION_KEY=

# Contraseña del usuario administrador de PostgreSQL
POSTGRES_PASSWORD=

# Contraseña del usuario de base de datos del Connector
CONNECTOR_DB_PASSWORD=

# Contraseña del usuario de base de datos de NiFi
NIFI_DB_PASSWORD=

# Contraseña del usuario exportador de métricas de PostgreSQL
POSTGRES_EXPORTER_PASSWORD=

# Contraseña del administrador de Fuseki
FUSEKI_ADMIN_PASSWORD=

# Contraseña del administrador de NiFi
NIFI_ADMIN_PASSWORD=
```

> **Generación de claves seguras:** Las claves `JWT_SECRET` y `VAULT_ENCRYPTION_KEY` deben ser valores aleatorios válidos. Puede generarlas usando `openssl` con los siguientes comandos:
> - **Para JWT_SECRET (64 bytes):** `openssl rand -base64 64 | tr -d '\n'`
> - **Para VAULT_ENCRYPTION_KEY (32 bytes):** `openssl rand -base64 32 | tr -d '\n'`
>
> Para el resto de contraseñas (`POSTGRES_PASSWORD`, `NIFI_DB_PASSWORD`, etc.), puede utilizar `pwgen`:
> - **Ejemplo (24 caracteres):** `pwgen 24`



> **Importante:** Aparte de `ENVIRONMENT`, `AWS_ACCOUNT_ID` y `DATASPACE_SERVICE_URL`, no modifique ninguna otra variable del archivo `.env`. El resto de parámetros están preconfigurados y no deben alterarse.

4. **Permisos del directorio config:** Ejecute el siguiente comando:
```bash
chmod -R 777 config
```

---

## 3. Instalación y configuración de AWS CLI

### 3.1. Instalación

Ejecute el siguiente comando para instalar la AWS CLI en Linux:

```bash
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
unzip awscliv2.zip
sudo ./aws/install
```

En Windows, descargue y ejecute el instalador: https://awscli.amazonaws.com/AWSCLIV2.msi

Verifique la instalación:

```bash
aws --version
```

### 3.2. Obtención de las credenciales

Las credenciales para descargar las imágenes ya están creadas y guardadas en AWS Secrets Manager, en la cuenta de PRO (`465594327292`). Para consultarlas necesita el usuario de la consola de AWS que le haya dado Seidor, con permiso para leer ese secreto.

1. Entre en la consola de AWS con su usuario y seleccione la región **Europa (Fráncfort), `eu-central-1`**. Secrets Manager solo muestra los secretos de la región seleccionada.
2. Abra **Secrets Manager** y entre en el secreto `coexphal-pro-connector-ecr-pull-creds`.
3. En la sección **Valor del secreto** (*Secret value*), pulse **Recuperar el valor del secreto** (*Retrieve secret value*).
4. Copie `aws_access_key_id` y `aws_secret_access_key` para el apartado siguiente.

> **Nota:** En IAM no podrá ver la clave secreta: AWS solo la muestra en el momento de crearla. Por eso se guarda en Secrets Manager. No intente crear usuarios ni claves nuevas: no hacen falta.

### 3.3. Configuración del perfil

Configure un perfil con las credenciales del secreto:

```bash
aws configure --profile coexphal
```

Introduzca los valores cuando se le solicite:

```
AWS Access Key ID:     <aws_access_key_id del secreto>
AWS Secret Access Key: <aws_secret_access_key del secreto>
Default region name:   eu-central-1
Default output format: json
```

> **Importante:** Escriba siempre los dos valores. Si el perfil ya existía y pulsa Intro sin escribir nada, `aws configure` conserva el valor anterior, y una clave nueva con un secreto antiguo da el error `The request signature we calculated does not match the signature you provided`.

---

## 4. Autenticación en el repositorio de imágenes (ECR)

Ejecute el siguiente comando para autenticarse en el registro privado de contenedores:

```bash
aws ecr get-login-password --region eu-central-1 --profile coexphal \
  | docker login --username AWS --password-stdin 465594327292.dkr.ecr.eu-central-1.amazonaws.com
```

> **Nota:** `465594327292` es la cuenta de PRO. Para DEV, use `313060311180`. Debe coincidir con `AWS_ACCOUNT_ID` del `.env`.
>
> Copie el comando tal cual: el usuario es literalmente `AWS` (`--username AWS`), no el Access Key ID, y la opción es `--password-stdin`.

Debería obtener el mensaje `Login Succeeded`.

---

## 5. Descarga e inicio de los servicios

Descargue las imágenes y arranque todos los contenedores en segundo plano:

```bash
docker compose pull
docker compose up -d
```
> **Nota:** Yasgui y Nifi fallarán en el docker compose pull porque las imágenes se buildean de manera local al ejecutar docker compose up -d.

Con esto el entorno quedará en funcionamiento. Los datos persisten en volúmenes de Docker, por lo que un reinicio de los contenedores no implica pérdida de información.

---

## 6. Configuración inicial de NiFi (Credenciales de base de datos)

Siga estos pasos para configurar las credenciales de acceso a las bases de datos en Apache NiFi:

1. **Acceder a NiFi:** Abra su navegador y diríjase a `http://localhost:8080/nifi` o `http://<IP>:8080/nifi` para iniciar sesión con las credenciales `admin/NIFI_ADMIN_PASSWORD`.

2. **Abrir Parameter Contexts:** En la interfaz de NiFi, abra el menú desplegable en la esquina superior derecha y haga clic en **Parameter Contexts**.

![Parameter Contexts](img/nifi/2.png)




3. **Editar Parámetros:** Haga clic en el icono del pincel para editar el contexto **DatocolorParameters**.

![Editar DatocolorParameters](img/nifi/3.png)




4. **Actualizar Contraseñas:** Localice los parámetros que terminan en `.pswd` (Apache Jena y Postgres). Haga clic en el pincel de cada uno para editarlos.

![Actualizar contraseñas](img/nifi/4.png)




5. **Insertar Valores:** Introduzca la contraseña correspondiente en el campo **Value**:

![Insertar contraseñas](img/nifi/5.png)




| Parámetro | Variable en `.env` |
|---|---|
| `jena.db.pswd` | `FUSEKI_ADMIN_PASSWORD` |
| `postgres.db.pswd` | `NIFI_DB_PASSWORD` |

<br>

6. **Aplicar cambios:** Haga clic en **Apply** para guardar los cambios en cada parámetro y finalmente en el botón **Apply** principal del Parameter Context.

![Aplicar cambios](img/nifi/6.png)




7. **Verificar:** Espere a que NiFi confirme la actualización de los cambios y cierre la ventana.

![Verificar](img/nifi/7.png)






---

## 7. Servicios disponibles y accesos (IP privada del servidor/máquina o localhost en función de dónde se se levante el entorno)


### Aplicación principal

| Servicio | Puerto | URL de acceso | Usuario | Contraseña |
|---|---|---|---|---|
| **Web Connector** | `4200` | `http://<IP>:4200` | — | — |
| **Connector API** | `8090` | `http://<IP>:8090` | — | — |
| **Data Wrapper API** | `8095` | `http://<IP>:8095` | — | — |
| **Dataplane** | `5050` | `http://<IP>:5050` | — | — |

### Gestión de datos

| Servicio | Puerto | URL de acceso | Usuario | Contraseña |
|---|---|---|---|---|
| **Apache NiFi** | `8080` | `http://<IP>:8080/nifi` | `admin` | La definida en `NIFI_ADMIN_PASSWORD` |
| **Jena Fuseki** | `3030` | `http://<IP>:3030` | `admin` | La definida en `FUSEKI_ADMIN_PASSWORD` |
| **YASGUI** | `80` | `http://<IP>` | — | — |

### Administración de base de datos

| Servicio | Puerto | URL de acceso | Usuario | Contraseña |
|---|---|---|---|---|
| **Adminer** | `15432` | `http://<IP>:15432` | `readonly_usr` | `readonly_usr_pwd` |
| **PostgreSQL** | `5432` | Conexión directa (psql / cliente SQL) | `postgres_admin` | La definida en `POSTGRES_PASSWORD` |

### Análisis y visualización

| Servicio | Puerto | URL de acceso | Usuario | Contraseña |
|---|---|---|---|---|
| **Metabase** | `4000` | `http://<IP>:4000` | `admin@metabase.com` | La definida en `MB_ADMIN_PASSWORD`* |
| **Grafana** | `3000` | `http://<IP>:3000` | Sin autenticación | — |


### Observabilidad (uso interno)

| Servicio | Puerto | Descripción |
|---|---|---|
| **Prometheus** | `9090` | Servidor de métricas |
| **Loki** | `3100` | Agregación de logs |
| **Alloy** | `12345` | Agente de telemetría |
| **Postgres Exporter** | `9187` | Exportador de métricas de PostgreSQL |
| **NiFi Metrics (JMX)** | `9094` | Exportador de métricas de NiFi |

---

## 8. Parada de los servicios

Para detener todos los contenedores sin eliminar los datos:

```bash
docker compose down
```

---

## 9. Comandos útiles

### 8.1. Ver logs de los servicios

Para ver los logs de todos los servicios en tiempo real:

```bash
docker compose logs -f
```

Para ver los logs de un servicio específico (ej. `connector`):

```bash
docker compose logs -f connector
```

### 8.2. Parada con borrado de datos (Reinicio completo)

Si desea detener el entorno y eliminar todos los datos almacenados en los volúmenes (empezar de cero):

```bash
docker compose down -v
```

### 8.3. Borrar los datos de un solo contenedor

Si necesita borrar solo los datos de un servicio concreto (ej. `postgres`), puede hacerlo de forma directa:

```bash
docker compose down -v postgres
docker compose up -d postgres
```


### 8.4. Listado de volúmenes docker

Para ver todos los volúmenes gestionados por Docker:

```bash
docker volume ls
```
