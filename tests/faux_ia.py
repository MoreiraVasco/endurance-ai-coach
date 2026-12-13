"""
Faux serveur local qui imite les IA autres que Gemini : API compatible OpenAI (OpenAI, Mistral, OpenRouter, LM Studio...),
API d'Ollama et API de Claude (réponse en flux, lue par le vrai SDK anthropic). Aucune requête ne sort de ce PC.

    import faux_ia
    faux_ia.demarrer()                      # les adresses des fournisseurs visent le faux serveur
    faux_ia.SCENARIO[:] = [faux_ia.ok({...}), faux_ia.erreur(503, "surchargé")]

Chaque demande de génération consomme la réponse suivante de SCENARIO et est notée dans GENERATIONS. Les clés contenant
« REFUSEE » sont refusées partout.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GENERATIONS: list[dict] = []
LECTURES: list[str] = []
SCENARIO: list = []
# Demandes des thèmes des blocs, à part comme dans faux_gemini : réponse vide sauf réponse prévue dans THEMES
GENERATIONS_THEMES: list[dict] = []
THEMES: list = []
CONTEXTE_OLLAMA = {"petit:1b": 8192}

MODELES = {
    "openai": [
        {"id": "gpt-6-luna", "created": 10}, {"id": "gpt-6.2-sol", "created": 30}, {"id": "gpt-6.3-pro", "created": 40},
        {"id": "text-embedding-4", "created": 50}, {"id": "gpt-image-3", "created": 60},
    ],
    "mistral": [
        {"id": "mistral-large-latest", "capabilities": {"completion_chat": True}, "deprecation": None},
        {"id": "mistral-embed", "capabilities": {"completion_chat": False}},
        {"id": "mistral-vieux", "capabilities": {"completion_chat": True}, "deprecation": "2026-10-31T00:00:00Z"},
    ],
    "openrouter": [
        {"id": "a/payant", "name": "A payant", "pricing": {"prompt": "0.001", "completion": "0.002"},
         "supported_parameters": ["structured_outputs"]},
        {"id": "z/libre:free", "name": "Z libre", "pricing": {"prompt": "0", "completion": "0"},
         "supported_parameters": ["response_format"]},
        {"id": "b/sans-json", "name": "B sans JSON", "pricing": {}, "supported_parameters": ["tools"]},
    ],
    "autre": [{"id": "modele-autre"}],
}


def ok(obj, fin: str = "stop", **plus):
    """Réponse réussie : dict sérialisé en JSON, ou contenu brut (texte, liste de morceaux)."""
    return {"contenu": json.dumps(obj, ensure_ascii=False) if isinstance(obj, dict) else obj, "fin": fin, **plus}


def erreur(statut: int, message: str, entetes: dict | None = None, **corps):
    return {"code": statut, "corps": {"error": {"message": message, **corps}}, "entetes": entetes or {}}


def brut(corps: dict):
    """Corps de réponse 200 renvoyé tel quel."""
    return {"code": 200, "corps": corps, "entetes": {}}


class _Reponses(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _envoyer(self, code: int, corps, type_contenu="application/json", entetes=None):
        donnees = corps if isinstance(corps, bytes) else json.dumps(corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(donnees)))
        for nom, valeur in (entetes or {}).items():
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(donnees)

    def _cle(self) -> str:
        return (self.headers.get("Authorization") or "").removeprefix("Bearer ") or self.headers.get("x-api-key") or ""

    def _refusee(self) -> bool:
        if "REFUSEE" not in self._cle():
            return False
        self._envoyer(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
        return True

    def do_GET(self):
        LECTURES.append(self.path)
        _, service, *reste = self.path.split("?")[0].split("/")
        chemin = "/".join(reste)
        if self.path == "/api/version":
            return self._envoyer(200, {"version": "0.20.0"})
        if self.path == "/api/tags":
            return self._envoyer(200, {"models": [
                {"name": "qwen:8b", "details": {"parameter_size": "8.2B", "quantization_level": "Q4_K_M"}},
                {"name": "petit:1b", "details": {}}]})
        if service == "redirige":
            return self._envoyer(302, {}, entetes={"Location": "http://127.0.0.1:9/ailleurs"})
        if service == "openrouter" and chemin == "models":
            return self._envoyer(200, {"data": MODELES["openrouter"]})  # liste publique, sans contrôle de la clé
        if self._refusee():
            return None
        if service == "anthropic" and chemin == "v1/models":
            return self._envoyer(200, {"data": [
                {"type": "model", "id": i, "display_name": n, "created_at": "2026-10-01T00:00:00Z"}
                for i, n in (("claude-opus-5-5", "Claude Opus 5.5"), ("claude-haiku-4-5", "Claude Haiku 4.5"))],
                "has_more": False, "first_id": None, "last_id": None})
        if service == "openrouter" and chemin == "key":
            return self._envoyer(200, {"data": {"limit": None}})
        if chemin == "models" and service in MODELES:
            return self._envoyer(200, {"object": "list", "data": MODELES[service]})
        return self._envoyer(404, {"error": {"message": "not found"}})

    def do_POST(self):
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        if self.path == "/api/show":
            taille = CONTEXTE_OLLAMA.get(corps.get("model"), 40960)
            return self._envoyer(200, {"model_info": {"general.architecture": "x", "x.context_length": taille}})
        themes = "sport_prioritaire" in json.dumps(corps)
        (GENERATIONS_THEMES if themes else GENERATIONS).append({
            "chemin": self.path, "cle": self._cle(), "corps": corps, "beta": self.headers.get("anthropic-beta")})
        if self._refusee():
            return None
        if themes:
            r = THEMES.pop(0) if THEMES else ok({"vision": "", "blocs": [{"bloc": 1}]})
        elif not SCENARIO:
            return self._envoyer(500, {"error": {"message": "génération non prévue par le scénario"}})
        else:
            r = SCENARIO.pop(0)
        if callable(r):
            r = r(corps)
        if "code" in r:
            return self._envoyer(r["code"], r["corps"], entetes=r["entetes"])
        if self.path == "/api/chat":
            return self._envoyer(200, {"message": {"role": "assistant", "content": r["contenu"]}, "done": True,
                                       "done_reason": r["fin"], "eval_count": r.get("tokens", 100),
                                       "eval_duration": r.get("duree_ns", 20_000_000_000)})
        if self.path.startswith("/anthropic/v1/messages"):
            return self._flux_claude(corps, r)
        return self._envoyer(200, {"choices": [{"finish_reason": r["fin"], "message": {
            "role": "assistant", "content": r["contenu"], "refusal": r.get("refus")}}]})

    def _flux_claude(self, corps: dict, r: dict) -> None:
        fin = {"stop": "end_turn", "length": "max_tokens"}.get(r["fin"], r["fin"])
        evenements = [
            {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": corps["model"], "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": r["contenu"]}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": fin, "stop_sequence": None}, "usage": {"output_tokens": 50}},
            {"type": "message_stop"},
        ]
        if r.get("erreur_flux"):
            evenements[4:] = [{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]
        texte = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in evenements)
        self._envoyer(200, texte.encode(), "text/event-stream")


def demarrer() -> str:
    """Lance le faux serveur et y dirige tous les fournisseurs ; renvoie son adresse."""
    from services import fournisseurs_ia  # noqa: PLC0415

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Reponses)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    adresse = f"http://127.0.0.1:{serveur.server_address[1]}"
    for nom in ("openai", "mistral", "openrouter"):
        fournisseurs_ia.FOURNISSEURS[nom]["adresse"] = f"{adresse}/{nom}"
    fournisseurs_ia.URL_ANTHROPIC = f"{adresse}/anthropic"
    return adresse


def reinitialiser(scenario: list | None = None) -> None:
    GENERATIONS.clear()
    GENERATIONS_THEMES.clear()
    THEMES.clear()
    LECTURES.clear()
    SCENARIO[:] = scenario or []
