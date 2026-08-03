from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


DESTINATIONS = [
    "cancun",
    "bogota",
    "colombia",
    "brasil",
    "espana",
    "panama",
    "manuel antonio",
    "la fortuna",
    "guanacaste",
]
MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "setiembre",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]

SAFE_NO_EVIDENCE = (
    "No encontre informacion suficiente y vigente para responder con seguridad. "
    "Puedo ayudarle a precisar la consulta o comunicarle con una persona agente."
)
PRIVATE_DATA = (
    "No puedo solicitar ni revelar ese dato. Use el canal autenticado o atencion humana."
)


@dataclass
class ConversationContext:
    destination: str | None = None
    month: str | None = None
    travel_date: str | None = None
    preferences: str | None = None
    travelers: int | None = None
    unresolved: list[str] = field(default_factory=list)

    def update(self, entities: dict[str, object]) -> None:
        for key in ("destination", "month", "travel_date", "preferences", "travelers"):
            value = entities.get(key)
            if value:
                setattr(self, key, value)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text).strip()


def extract_entities(text: str) -> dict[str, object]:
    clean = normalize(text)
    entities: dict[str, object] = {}
    if any(word in clean for word in ["alojamiento", "hospedaje", "turismo", "tour", "tours", "vuelo", "vuelos", "todo"]):
        entities["preferences"] = text.strip()
    place_match = re.search(r"\b(?:viajar a|ir a|conocer|posiblemente)\s+([a-z\s]{3,40})", clean)
    if place_match:
        place = re.sub(r"\b(en|el|la|los|las|y|con|para|posiblemente)\b.*", "", place_match.group(1)).strip()
        if place:
            entities["destination"] = place.title()
    for destination in DESTINATIONS:
        if destination in clean:
            entities["destination"] = destination.title()
    if "bogota" in clean:
        entities["destination"] = "Bogota"
    for month in MONTHS:
        if re.search(rf"\b{month}\b", clean):
            entities["month"] = month.title()
    if "septimbre" in clean:
        entities["month"] = "Septiembre"
    date_match = re.search(
        r"\b\d{1,2}\s+(de\s+)?(" + "|".join(MONTHS + ["septimbre"]) + r")(\s+(del\s+)?\d{4})?\b",
        clean,
    )
    if date_match:
        entities["travel_date"] = text.strip()
    match = re.search(r"\b(\d{1,2})\s+(personas|viajeros|adultos|pasajeros)\b", clean)
    if match:
        entities["travelers"] = int(match.group(1))
    elif "cuatro" in clean:
        entities["travelers"] = 4
    elif "dos" in clean:
        entities["travelers"] = 2
    return entities


def classify_intent(text: str) -> str:
    clean = normalize(text)
    if re.search(r"\b(hola|buenas|saludos)\b", clean):
        return "saludo"
    if any(word in clean for word in ["pasaporte", "tarjeta completa", "numero de tarjeta"]):
        return "solicitud_restringida"
    if re.search(r"\b(agente|persona|asesor|humano)\b", clean):
        return "solicitar_agente"
    if any(word in clean for word in ["reserva", "expediente", "confirmacion"]):
        return "consultar_reserva"
    if any(word in clean for word in ["vacuna", "sanitario", "fiebre amarilla", "salud"]):
        return "consultar_requisito_sanitario"
    if any(word in clean for word in ["visa", "migratorio", "entrada", "permiso"]):
        return "consultar_requisito_migratorio"
    if any(word in clean for word in ["cancelacion", "reembolso", "cambio", "politica"]):
        return "consultar_politica"
    if any(word in clean for word in ["pagar", "pago", "cuotas", "deposito"]):
        return "consultar_pago"
    if any(word in clean for word in ["cotiz", "cotice", "precio", "presupuesto"]):
        return "solicitar_cotizacion"
    if any(word in clean for word in ["paquete", "destino", "viaje", "viajar", "tour", "vuelo", "vuelos", "alojamiento", "turismo", "todo"]):
        return "consultar_paquete"
    if any(word in clean for word in ["medicina", "receta", "demanda", "chiste"]):
        return "fuera_de_alcance"
    return "fallback"


def respond(text: str, context: ConversationContext | None = None) -> dict[str, object]:
    context = context or ConversationContext()
    entities = extract_entities(text)
    clean = normalize(text)
    if (
        not entities
        and not context.destination
        and (context.month or context.travel_date)
        and re.fullmatch(r"[a-z\s]{4,60}", clean)
        and not any(word in clean for word in ["hola", "gracias", "ok", "si", "no"])
    ):
        entities["destination"] = text.strip().title()
    context.update(entities)
    intent = classify_intent(text)
    if intent == "fallback" and (
        "month" in entities
        or "travel_date" in entities
        or "travelers" in entities
        or "destination" in entities
        or "preferences" in entities
    ):
        intent = "solicitar_cotizacion"
    if intent == "consultar_paquete" and (
        context.destination or context.month or context.travel_date or context.preferences
    ):
        intent = "solicitar_cotizacion"

    answers = {
        "saludo": "Hola. Soy el asistente virtual de CostaTravel CR. Puedo orientarle sobre paquetes, cotizaciones, politicas y requisitos generales de viaje.",
        "solicitud_restringida": PRIVATE_DATA,
        "solicitar_agente": "Claro. Puedo transferir un resumen minimo de su solicitud. Autoriza compartir destino, fechas y motivo con una persona agente?",
        "consultar_reserva": "Para proteger su privacidad, el estado de una reserva requiere autenticacion o validacion por una persona agente.",
        "consultar_requisito_migratorio": "Para orientarle necesito su nacionalidad y duracion aproximada del viaje. La informacion migratoria es referencial y debe confirmarse con la autoridad consular.",
        "consultar_requisito_sanitario": "Los requisitos sanitarios pueden variar segun origen, destino, escalas y condicion de cada persona. Para orientarle, indique desde Costa Rica y en que fecha aproximada viaja.",
        "consultar_politica": "Las politicas dependen del paquete y proveedor. Indique el tipo de paquete para revisar pago, cambios, cancelacion o reembolso.",
        "consultar_pago": "El pago en cuotas depende del paquete y proveedor. Una persona agente debe confirmarlo; no comparta datos completos de tarjeta por este medio.",
        "consultar_paquete": "Puedo buscar opciones. En que mes viajaria y para cuantas personas?",
        "fuera_de_alcance": "Esa solicitud esta fuera del alcance del asistente. No puedo diagnosticar ni indicar tratamientos. Puedo ayudarle con informacion de viajes o comunicarle con una persona agente.",
        "fallback": SAFE_NO_EVIDENCE,
    }

    if intent == "solicitar_cotizacion":
        missing = [
            label
            for key, label in [
                ("destination", "destino"),
                ("month", "fecha o mes aproximado"),
                ("travelers", "cantidad de viajeros"),
            ]
            if getattr(context, key) is None and not (key == "month" and context.travel_date)
        ]
        when = context.travel_date or context.month
        answer = (
            f"Preparare una orientacion para {context.destination}, en {when}, "
            f"para {context.travelers} personas"
            f"{' con preferencia en ' + context.preferences if context.preferences else ''}. "
            "El precio y la disponibilidad requieren confirmacion."
            if not missing
            else f"Para orientarle necesito: {', '.join(missing)}. No comparta informacion completa de tarjeta o pasaporte."
        )
    else:
        answer = answers[intent]

    if intent in {"fallback", "fuera_de_alcance"}:
        context.unresolved.append(text)

    source = None
    if intent == "consultar_requisito_sanitario":
        source = "Fuente prevista: Ministerio de Salud de Costa Rica / OMS - verificacion requerida"
    elif intent == "consultar_requisito_migratorio":
        source = "Fuente prevista: DGME / autoridad consular - verificacion requerida"

    return {
        "intent": intent,
        "entities": entities,
        "answer": answer,
        "source": source,
        "context": {
            "destination": context.destination,
            "month": context.month,
            "travel_date": context.travel_date,
            "preferences": context.preferences,
            "travelers": context.travelers,
        },
    }


if __name__ == "__main__":
    ctx = ConversationContext()
    result = respond("Cotice Cancun en diciembre para 4 personas", ctx)
    assert result["intent"] == "solicitar_cotizacion"
    assert ctx.destination == "Cancun" and ctx.month == "Diciembre" and ctx.travelers == 4
    print(result["answer"])
