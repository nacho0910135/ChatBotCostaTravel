from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from prototype_engine import ConversationContext, respond


MODEL = os.environ.get("OLLAMA_MODEL", "gemma4:latest")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
PORT = int(os.environ.get("PORT", "8000"))
SESSIONS: dict[str, dict[str, object]] = {}

KNOWLEDGE = """
CostaTravel CR es una agencia de viajes en Costa Rica. Servicios: paquetes
nacionales e internacionales, vuelos, alojamiento, visitas guiadas, alquiler de
vehiculos y asesoria inicial. No procesa pagos, no emite boletos y no confirma
reservas por chat sin validacion humana.

Paquetes de demostracion:
- Cancun: playa, hotel y tours opcionales. Precio y disponibilidad sujetos a confirmacion.
- La Fortuna: volcan, aguas termales y aventura.
- Manuel Antonio: playa, parque nacional y hospedaje.
- Guanacaste: playa, descanso y tours familiares.

Orientacion general para Bogota, Colombia:
- Zonas de alojamiento sugeridas para turismo: Chapinero, Zona T/Parque 93, Usaquen y La Candelaria si desea estar cerca del centro historico.
- Actividades habituales: Monserrate, La Candelaria, Museo del Oro, Museo Botero, Usaquen, tour gastronomico y excursion a la Catedral de Sal de Zipaquira.
- Para paquete completo, ofrecer vuelos, alojamiento y tours. Recomendar confirmar presupuesto, cantidad de viajeros y estilo de hotel.
- Para vuelos, indicar que se puede orientar con fecha y destino, pero precio y disponibilidad requieren confirmacion humana.

Politicas: pagos, cambios, cancelaciones, cuotas y reembolsos dependen del
proveedor y paquete. Nunca solicites numeros completos de tarjeta, pasaporte ni
datos privados de terceros.

Requisitos migratorios y sanitarios: siempre son referenciales. Pide
nacionalidad, origen, destino, escalas y fecha aproximada cuando falten datos.
Recomienda verificar con DGME, autoridad consular, Ministerio de Salud u OMS.
"""

SYSTEM_PROMPT = f"""
Eres el asistente virtual de CostaTravel CR. Responde en espanol claro, breve y
util. Usa solo la informacion de conocimiento y el contexto confirmado.

Reglas:
1. No inventes precios, disponibilidad, visas, vacunas, politicas ni estados de reserva.
2. No conviertas la conversacion en formulario. Primero da ayuda concreta con lo que ya sabes; al final pide solo el dato minimo que falte.
3. Migracion y salud son informacion referencial y deben verificarse con autoridad oficial.
4. No solicites ni reveles tarjetas completas, pasaportes o datos de terceros.
5. No proceses pagos, emitas boletos ni confirmes reservas.
6. Si el tema esta fuera de viajes, redirige amablemente o recomienda atencion humana.
7. Si el usuario dice "todo", entiende paquete completo: vuelos, alojamiento y turismo.
8. Si faltan viajeros, no repitas destino, fecha ni servicios; solo pregunta cantidad de viajeros.
9. Cuando el usuario ya dio destino y servicios, ofrece ideas concretas del viaje antes de pedir el dato faltante.

Conocimiento:
{KNOWLEDGE}
""".strip()


def ask_ollama(message: str, rule_result: dict[str, object], history: list[dict[str, str]]) -> str:
    recent = "\n".join(f"{item['role']}: {item['content']}" for item in history[-8:])
    payload = {
        "model": MODEL,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Consulta: {message}\n"
                    f"Intencion detectada: {rule_result['intent']}\n"
                    f"Entidades detectadas: {rule_result['entities']}\n"
                    f"Contexto confirmado: {rule_result['context']}\n"
                    f"Historial reciente:\n{recent}\n"
                    f"Respuesta segura base: {rule_result['answer']}\n"
                    "Responde usando lo ya dicho. Da una recomendacion inicial util y no vuelvas a pedir datos ya presentes."
                ),
            },
        ],
        "options": {"temperature": 0.2, "num_predict": 220},
        "think": False,
    }
    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Ollama no respondio. Abra Ollama y vuelva a intentar.") from exc
    return data.get("message", {}).get("content", "").strip() or str(rule_result["answer"])


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/chat":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        message = str(body.get("message", ""))[:1000].strip()
        session_id = str(body.get("sessionId", "default"))[:80] or "default"
        if not message:
            self.send_json({"answer": "Escriba una consulta para poder ayudarle."}, 400)
            return

        session = SESSIONS.setdefault(
            session_id, {"context": ConversationContext(), "history": []}
        )
        context = session["context"]
        history = session["history"]
        rule_result = respond(message, context)
        intent = rule_result["intent"]
        history.append({"role": "usuario", "content": message})
        if intent in {"solicitud_restringida", "fuera_de_alcance", "consultar_reserva"}:
            answer = str(rule_result["answer"])
        else:
            try:
                answer = ask_ollama(message, rule_result, history)
            except RuntimeError as exc:
                self.send_json({"answer": str(exc), "intent": intent, "model": MODEL}, 503)
                return
        history.append({"role": "asistente", "content": answer})
        del history[:-10]

        self.send_json(
            {
                "answer": answer,
                "intent": intent,
                "source": rule_result.get("source"),
                "model": MODEL,
            }
        )

    def send_json(self, payload: dict[str, object], status: int = 200) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    print(f"CostaTravel CR IA: http://localhost:{PORT}/prototype.html")
    print(f"Modelo Ollama: {MODEL}")
    ThreadingHTTPServer(("localhost", PORT), Handler).serve_forever()
