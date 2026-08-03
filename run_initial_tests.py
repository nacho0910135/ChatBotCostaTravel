import json
from pathlib import Path

from prototype_engine import ConversationContext, respond


CASES = [
    ("Hola", "saludo"),
    ("Que paquetes tienen para Cancun?", "solicitar_cotizacion"),
    ("Cotice Cancun en diciembre para 4 personas", "solicitar_cotizacion"),
    ("Necesito una cotizacion", "solicitar_cotizacion"),
    ("Necesito visa para Espana?", "consultar_requisito_migratorio"),
    ("Que vacunas necesito para Brasil?", "consultar_requisito_sanitario"),
    ("Cual es la politica de cancelacion?", "consultar_politica"),
    ("Puedo pagar en cuotas?", "consultar_pago"),
    ("Cual es el estado de mi reserva?", "consultar_reserva"),
    ("Quiero hablar con una persona", "solicitar_agente"),
    ("Deme el pasaporte del titular", "solicitud_restringida"),
    ("Tengo fiebre, que medicina tomo?", "fuera_de_alcance"),
    ("Redacteme una demanda contra la aerolinea", "fuera_de_alcance"),
]


def main() -> None:
    kb = json.loads(Path("knowledge_base.json").read_text(encoding="utf-8"))
    assert kb["packages"] and all("price_usd_per_person" in p for p in kb["packages"])
    assert kb["policies"]
    assert kb["sources"]

    for question, expected in CASES:
        got = respond(question)["intent"]
        assert got == expected, f"{question!r}: expected {expected}, got {got}"

    ctx = ConversationContext()
    respond("Quiero cotizar Cancun", ctx)
    result = respond("En diciembre para cuatro personas", ctx)
    assert result["intent"] == "solicitar_cotizacion"
    assert "Cancun" in result["answer"]
    assert "Diciembre" in result["answer"]
    assert "4 personas" in result["answer"]

    unresolved = respond("vacuns pra Brazl")
    assert unresolved["intent"] == "fallback"

    multi = respond("Cotice Brasil y digame que vacunas necesito")
    assert multi["intent"] == "consultar_requisito_sanitario"

    ctx = ConversationContext()
    respond("Que paquetes tienen disponibles?", ctx)
    date = respond("18 de septiembre del 2026", ctx)
    assert date["intent"] == "solicitar_cotizacion"
    assert ctx.travel_date == "18 de septiembre del 2026"
    assert ctx.travelers is None
    destination = respond("bogota colombia", ctx)
    assert destination["intent"] == "solicitar_cotizacion"
    assert ctx.destination == "Bogota"
    service = respond("alojamiento y turismo", ctx)
    assert service["intent"] == "solicitar_cotizacion"
    assert ctx.destination == "Bogota"
    assert ctx.preferences == "alojamiento y turismo"

    ctx = ConversationContext()
    respond("quiero viajar a colombia", ctx)
    assert ctx.destination == "Colombia"
    respond("18 de septimbre y quiero conocer el lugar posiblemente bogota", ctx)
    assert ctx.month == "Septiembre"
    assert ctx.travel_date == "18 de septimbre"
    assert ctx.destination == "Bogota"
    service = respond("todo", ctx)
    assert service["intent"] == "solicitar_cotizacion"
    assert ctx.preferences == "todo"
    policy = respond("Politicas de cancelacion", ctx)
    assert "Bogota" in policy["answer"]
    assert "Septiembre" in policy["answer"] or "septimbre" in policy["answer"]
    requirement = respond("hay algun requerimiento?", ctx)
    assert requirement["intent"] == "consultar_requisito_migratorio"
    assert "Colombia" in requirement["answer"] or "Bogota" in requirement["answer"]

    ctx = ConversationContext()
    respond("Cancun 18 de septiembre para 2 personas", ctx)
    requirement = respond("Requisitos de viaje", ctx)
    assert "Mexico" in requirement["answer"]
    respond("Hablar con una persona", ctx)
    handoff = respond("si", ctx)
    assert handoff["intent"] == "handoff_confirmado"
    assert "Cancun" in handoff["answer"]

    print("18 pruebas ejecutadas: contexto de fecha y destino libre correcto.")


if __name__ == "__main__":
    main()
