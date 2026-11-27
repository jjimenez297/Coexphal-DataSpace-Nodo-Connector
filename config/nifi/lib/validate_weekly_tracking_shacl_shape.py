import sys
import json
from pyshacl import validate
from rdflib import Graph, Namespace

# Contenido SHACL como base de validación
shacl_shape = """
@prefix dash:   <http://datashapes.org/dash#> .
@prefix rdf:    <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:   <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh:     <http://www.w3.org/ns/shacl#> .
@prefix shapes: <https://shacl-play.sparna.fr/shapes/> .
@prefix xsd:    <http://www.w3.org/2001/XMLSchema#> .


#####################################################################
# SHAPE PRINCIPAL: observation
#####################################################################
shapes:observation  rdf:type  sh:NodeShape ;
        rdfs:label      "observation"@en ;
        sh:property     shapes:observation_identifier ,        
                        shapes:observation_observationYear ,
                        shapes:observation_observationMonth ,
                        shapes:observation_campaign ,
                        shapes:observation_Product ,
                        shapes:observation_Variety ,
                        shapes:observation_avgPrice ,
                        shapes:observation_avgPricePrevWeek ,
                        shapes:observation_avgPricePrevYear ,
                        shapes:observation_diffPercentPricePrevWeek ,
                        shapes:observation_diffPercentPricePrevYear ,
                        shapes:observation_diffPercentWeightPrevWeek ,
                        shapes:observation_diffPercentWeightPrevYear;
        sh:targetClass  <http://schema.org/observation> .

# --- Propiedades literales simples ---
shapes:observation_identifier
        sh:datatype  xsd:string ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/identifier> .

shapes:observation_observationYear
        sh:datatype  xsd:integer ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/observationYear> .

shapes:observation_observationMonth
        sh:datatype  xsd:integer ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/observationMonth> .

shapes:observation_campaign
        sh:datatype  xsd:integer ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/campaign> .

# --- Propiedades que son IRI a entidades externas ---
shapes:observation_Product
        sh:class     <http://schema.org/Product> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/Product> .

shapes:observation_Variety
        sh:class     <http://schema.org/Variety> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/Variety> .

# --- Propiedades que son QuantitativeValue (BlankNode) ---
shapes:observation_avgPrice
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/avgPrice> .

shapes:observation_avgPricePrevWeek
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/avgPricePrevWeek> .

shapes:observation_avgPricePrevYear
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/avgPricePrevYear> .

shapes:observation_diffPercentPricePrevWeek
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/diffPercentPricePrevWeek> .

shapes:observation_diffPercentPricePrevYear
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/diffPercentPricePrevYear> .

shapes:observation_diffPercentWeightPrevWeek
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/diffPercentWeightPrevWeek> .

shapes:observation_diffPercentWeightPrevYear
        sh:class     <http://schema.org/QuantitativeValue> ;
        sh:maxCount  1 ; 
        sh:path      <http://schema.org/diffPercentWeightPrevYear> .

#####################################################################
# SHAPE GENERAL PARA QuantitativeValue (con restricciones en value y unitText)
#####################################################################
shapes:QuantitativeValue  rdf:type sh:NodeShape ;
        rdfs:label      "QuantitativeValue"@en ;
        sh:property     shapes:QuantitativeValue_unitText ,
                        shapes:QuantitativeValue_value ;
        sh:targetClass  <http://schema.org/QuantitativeValue> .

# unitText: solo permite valores definidos y patrón. Ej: kg, €/kg o %
shapes:QuantitativeValue_unitText
        sh:path <http://schema.org/unitText> ;
        sh:datatype  xsd:string ;
        sh:maxCount  1 ; 
        sh:in ( "kg" "€/kg" "%" ) ;
        sh:message "La unidad debe ser: kg, €/kg o %" .

# value: debe ser double o integer
shapes:QuantitativeValue_value
        sh:path <http://schema.org/value> ;
        sh:or (
           [ sh:datatype xsd:double ]
           [ sh:datatype xsd:integer ]
        ) ;
        sh:maxCount 1 ;
        sh:message "El valor debe ser un double o integer" .

#####################################################################
# SHAPE: Product
#####################################################################
shapes:Product  rdf:type  sh:NodeShape ;
        rdfs:label      "Product"@en ;
        sh:property     shapes:Product_name ;
        sh:targetClass  <http://schema.org/Product> .

shapes:Product_name  dash:propertyRole  dash:LabelRole ;
        sh:datatype        xsd:string ;
        sh:maxCount        1 ; 
        sh:minCount        1 ;
        sh:path            <http://schema.org/name> .

#####################################################################
# SHAPE: Variety
#####################################################################
shapes:Variety  rdf:type  sh:NodeShape ;
        rdfs:label      "Variety"@en ;
        sh:property     shapes:Variety_name ;
        sh:targetClass  <http://schema.org/Variety> .

shapes:Variety_name  dash:propertyRole  dash:LabelRole ;
        sh:datatype        xsd:string ;
        sh:maxCount        1 ; 
        sh:minCount        1 ;
        sh:path            <http://schema.org/name> .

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