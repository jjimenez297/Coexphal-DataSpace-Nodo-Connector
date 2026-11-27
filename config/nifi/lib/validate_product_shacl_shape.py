import sys
import json
from pyshacl import validate
from rdflib import Graph, Namespace


# Contenido SHACL como base de validación
shacl_shape = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix schema: <http://schema.org/> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .

<#ProductShape>
    a sh:NodeShape ;
    sh:targetClass schema:Product ;

    sh:property [
        sh:path schema:name ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
    ] ;
    sh:property [
        sh:path schema:identifier ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
    ] ;
    sh:property [
        sh:path schema:category ;
        sh:node <#CategoryShape> ;
        sh:minCount 1 ;
    ] .

<#CategoryShape>
    a sh:NodeShape ;
    sh:targetClass skos:Concept ;

    sh:property [
        sh:path skos:prefLabel ;
        sh:datatype rdf:langString ;
        sh:minCount 1 ;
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
from rdflib import Dataset
dataset = Dataset()
dataset.parse(data=rdf_data, format="json-ld")

# Combinar todos los grafos (nombrados + default) en uno solo para validación
data_graph = Graph()
for context in dataset.graphs():
    for triple in context:
        data_graph.add(triple)

shacl_graph = Graph()
shacl_graph.parse(data=shacl_shape, format="turtle")

# Ejecuta la validación
conforms, graph, text = validate(
    data_graph,
    shacl_graph=shacl_graph,
    inference='rdfs',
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
    print(json.dumps(summary, ensure_ascii=False))


    sys.exit(2) # Termina con exit code 2 si no conforma (NiFi lo marca como 'nonzero status')
else:
    sys.exit(0) # Termina con exit code 0 si conforme (NiFi lo marca como 'success')