import sys
import json
from pyshacl import validate
from rdflib import Dataset, Graph, Namespace


# Contenido SHACL como base de validación
shacl_shape = """
@prefix sh:     <http://www.w3.org/ns/shacl#> .
@prefix sosa:   <http://www.w3.org/ns/sosa/> .
@prefix ssn:    <http://www.w3.org/ns/ssn/> .
@prefix schema: <https://schema.org/> .
@prefix qudt:   <http://qudt.org/schema/qudt/> .
@prefix unit:   <http://qudt.org/vocab/unit/> .
@prefix weather: <http://example.com/weather/> .
@prefix xsd:    <http://www.w3.org/2001/XMLSchema#> .
@prefix ex:     <http://example.com/shapes/> .

#################################################################
# Shape: sosa:Observation
#################################################################
ex:ObservationShape
    a sh:NodeShape ;
    sh:targetClass sosa:Observation ;

    sh:property [
        sh:path schema:identifier ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:message "La observación debe tener exactamente un schema:identifier." ;
    ] ;

    sh:property [
        sh:path sosa:resultTime ;
        sh:nodeKind sh:Literal ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:message "sosa:resultTime debe ser una fecha/hora en formato ISO 8601." ;
    ] ;

    sh:property [
        sh:path sosa:hasFeatureOfInterest ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:node ex:PlaceShape ;
        sh:message "sosa:hasFeatureOfInterest debe referenciar exactamente un schema:Place válido." ;
    ] ;

    sh:property [
        sh:path sosa:hasResult ;
        sh:minCount 1 ;
        sh:node ex:QuantityValueShape ;
        sh:message "sosa:hasResult debe contener al menos un qudt:QuantityValue válido." ;
    ] .

#################################################################
# Shape: schema:Place
#################################################################
ex:PlaceShape
    a sh:NodeShape ;
    sh:class schema:Place ;

    sh:property [
        sh:path schema:name ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:message "schema:Place debe tener un schema:name." ;
    ] ;

    sh:property [
        sh:path schema:geo ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:node ex:GeoCoordinatesShape ;
        sh:message "schema:geo debe referenciar exactamente un schema:GeoCoordinates válido." ;
    ] .

#################################################################
# Shape: schema:GeoCoordinates
#################################################################
ex:GeoCoordinatesShape
    a sh:NodeShape ;
    sh:class schema:GeoCoordinates ;

    sh:property [
        sh:path schema:latitude ;
        sh:datatype xsd:double ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:minInclusive -90 ;
        sh:maxInclusive 90 ;
        sh:message "schema:latitude debe ser un double entre -90 y 90." ;
    ] ;

    sh:property [
        sh:path schema:longitude ;
        sh:datatype xsd:double ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:minInclusive -180 ;
        sh:maxInclusive 180 ;
        sh:message "schema:longitude debe ser un double entre -180 y 180." ;
    ] .

#################################################################
# Shape: qudt:QuantityValue
#################################################################
ex:QuantityValueShape
    a sh:NodeShape ;
    sh:class qudt:QuantityValue ;

    sh:property [
        sh:path sosa:observedProperty ;
        sh:nodeKind sh:IRI ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:in (
            weather:dailySolarRadiation
            schema:temperature
            weather:dailyRelativeHumidity
            weather:dailyMinTemperature
            weather:dailyMaxTemperature
            weather:dailyMinRelativeHumidity
            weather:dailyMaxRelativeHumidity
        ) ;
        sh:message "sosa:observedProperty debe ser una propiedad reconocida (dailySolarRadiation, temperature, dailyRelativeHumidity, dailyMinTemperature, dailyMaxTemperature, dailyMinRelativeHumidity, dailyMaxRelativeHumidity)." ;
    ] ;

    sh:property [
        sh:path qudt:numericValue ;
        sh:datatype xsd:double ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:message "qudt:numericValue debe ser un número de tipo double." ;
    ] ;

    sh:property [
        sh:path qudt:unit ;
        sh:nodeKind sh:IRI ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:in (
            unit:KiloW-HR-PER-M2
            unit:DEG_C
            unit:PERCENT
        ) ;
        sh:message "qudt:unit debe ser una unidad reconocida (KiloW-HR-PER-M2, DEG_C, PERCENT)." ;
    ] .
"""

# Leer datos RDF en formato JSON-LD desde stdin:
rdf_data = sys.stdin.read()

# Intentar parsear el JSON-LD a un objeto Python solo una vez
try:
    registro_original = json.loads(rdf_data)
except Exception:
    registro_original = None  # Si no es formato JSON, se pone como None

# Cargar los grafos para validación (datos y shape)
# Usar Dataset para soportar grafos nombrados con @graph
dataset = Dataset()
dataset.parse(data=rdf_data, format="json-ld")

# Combinar todos los grafos (nombrados + default) en uno solo para validación
data_graph = Graph()
data_graph.addN((s, p, o, data_graph) for s, p, o, _ in dataset.quads((None, None, None, None)))

shacl_graph = Graph()
shacl_graph.parse(data=shacl_shape, format="turtle")

# Ejecuta la validación
conforms, graph, text = validate(
    data_graph,
    shacl_graph=shacl_graph,
    inference='none',
    allow_warnings=True
)

# Si la validación es conforme, en Nifi se continua procesando el registro en JSON-LD
# Si la validación no es conforme, se genera un JSON que incluye el registro afectado y los errores asociados al mismo.

if not conforms:

    # Intentar extraer el identificador principal del registro
    main_obj = None
    if isinstance(registro_original, list) and registro_original:
        main_obj = registro_original[0]
    elif isinstance(registro_original, dict):
        main_obj = registro_original

    # Busca posibles ids
    registro_id = main_obj.get("@id") or main_obj.get("schema:identifier") if main_obj else "desconocido"

   
    # Extraer violaciones del graph de results de pyshacl
    SH = Namespace("http://www.w3.org/ns/shacl#")

    # Campos relevantes de la especificación SHACL ValidationResult
    VTYPES = (
        ("severity", SH.severity),
        ("source_shape", SH.sourceShape),
        ("focus_node", SH.focusNode),
        ("value_node", SH.valueNode),
        ("result_path", SH.resultPath),
        ("message", SH.resultMessage),
        ("constraint_component", SH.constraintComponent),
    )
    errors = []

    # Iterar sobre todos los nodos resultado de violaciones
    for result in graph.subjects(predicate=None, object=SH.ValidationResult):
        error_obj = {}
        # Extraer cada propiedad relevante y añadirla al objeto de error
        for json_name, pred in VTYPES:
            val = graph.value(result, pred)
            if val is not None:
                error_obj[json_name] = str(val)  # Convertir a string para asegurar serialización JSON
        errors.append(error_obj)

    # Ensamblar el resumen de errores estructurado
    summary = {
        "conforms": False,
        "errors": errors,
        "invalid_record": registro_original
    }
    # Imprimir el resumen como JSON estructurado y legible
    print(json.dumps(summary, ensure_ascii=False, indent=2))


    sys.exit(2) # Termina con exit code 2 si no conforma (NiFi lo marca como 'nonzero status')
else:
    sys.exit(0) # Termina con exit code 0 si conforme (NiFi lo marca como 'success')