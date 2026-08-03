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
KB_PATH = Path(__file__).with_name("knowledge_base.json")


def load_kb() -> dict[str, object]:
    return json.loads(KB_PATH.read_text(encoding="utf-8"))


def source_line(kb: dict[str, object], source_id: str | None) -> str:
    for source in kb["sources"]:
        if source["id"] == source_id:
            return f"Fuente: {source['institution']} - {source['title']} ({source['reviewed_at']})."
    return "Fuente: base de conocimiento CostaTravel CR."


def build_knowledge(kb: dict[str, object]) -> str:
    packages = "\n".join(
        "- {title} ({destination}, {country}): {style}, {price_usd_per_person} {currency} por persona. Incluye: {includes}. Vigente hasta {valid_until}. {source}".format(
            includes=", ".join(package["includes"]),
            source=source_line(kb, package["source_id"]),
            **{key: value for key, value in package.items() if key != "includes"},
        )
        for package in kb["packages"]
    )
    policies = "\n".join(
        f"- {policy['category']}: {policy['text']} {source_line(kb, policy['source_id'])}"
        for policy in kb["policies"]
    )
    requirements = "\n".join(
        f"- {item['country']}: {item['text']} {source_line(kb, item['source_id'])}"
        for item in kb["requirements"]
    )
    return f"""
{kb['business']['name']}: {kb['business']['description']}
Limites: {' '.join(kb['business']['limits'])}

Paquetes:
{packages}

Politicas:
{policies}

Requisitos:
{requirements}

Orientacion general para Bogota: alojamientos sugeridos en Chapinero, Zona T/Parque 93, Usaquen y La Candelaria. Actividades: Monserrate, Museo del Oro, Museo Botero, tour gastronomico y Catedral de Sal de Zipaquira.
""".strip()


KB = load_kb()
KNOWLEDGE = build_knowledge(KB)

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


def country_for(destination: str | None) -> str | None:
    for package in KB["packages"]:
        if destination and package["destination"].lower() == destination.lower():
            return package["country"]
    return {"Bogota": "Colombia", "Colombia": "Colombia", "Cancun": "Mexico"}.get(destination or "")


def direct_answer(rule_result: dict[str, object]) -> tuple[str, str | None]:
    context = rule_result["context"]
    intent = rule_result["intent"]
    trip = ", ".join(
        part
        for part in [
            f"destino {context['destination']}" if context.get("destination") else "",
            f"fecha {context['travel_date'] or context['month']}" if (context.get("travel_date") or context.get("month")) else "",
            f"{context['travelers']} personas" if context.get("travelers") else "",
            f"servicios: {context['preferences']}" if context.get("preferences") else "",
        ]
        if part
    )
    prefix = f"Para su viaje ({trip}), " if trip else ""

    if intent == "consultar_politica":
        text = " ".join(policy["text"] for policy in KB["policies"])
        return f"{prefix}{text}", source_line(KB, "src-policies")

    if intent in {"consultar_requisito_migratorio", "consultar_requisito_sanitario"}:
        country = country_for(context.get("destination")) or "el pais de destino"
        item = next((item for item in KB["requirements"] if item["country"] == country), None)
        source = source_line(KB, item["source_id"] if item else "src-dgme")
        text = item["text"] if item else "Verifique requisitos migratorios y sanitarios con la autoridad oficial antes del viaje."
        return f"{prefix}{text}", source

    return str(rule_result["answer"]), rule_result.get("source")


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/knowledge":
            self.send_json(KB)
            return
        super().do_GET()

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
        if intent in {
            "solicitud_restringida",
            "fuera_de_alcance",
            "consultar_reserva",
            "handoff_confirmado",
            "consultar_politica",
            "consultar_requisito_migratorio",
            "consultar_requisito_sanitario",
        }:
            answer, source = direct_answer(rule_result)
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
                "source": source if "source" in locals() else rule_result.get("source"),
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
