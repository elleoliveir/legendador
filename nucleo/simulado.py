"""Modelo de mentira para testar o pipeline sem Ollama nem internet.

Use com provedor: simulado no config. Ele "traduz" colocando um prefixo no texto.
"""
import json
import re

from .llm import ClienteBase, ErroModelo, estimar_tokens


class Simulado(ClienteBase):
    def __init__(self, modelo="simulado"):
        super().__init__()
        self.modelo = modelo

    def nome(self):
        return f"simulado:{self.modelo}"

    def checar(self):
        return True

    def gerar_json(self, sistema, usuario, schema):
        # modelo "cotaN": simula uma cota que acaba depois de N requisições (para testes de retomada)
        m = re.fullmatch(r"cota(\d+)", self.modelo)
        if m and self.uso["requisicoes"] >= int(m.group(1)):
            raise ErroModelo("Cota esgotada (simulada)")
        resposta = self._responder(usuario, schema)
        if "VAZIO" in sistema and "revisoes" in resposta:   # modo econômico: A/B sem mudança vêm vazios
            for r in resposta["revisoes"]:
                if r["escolha"] in ("A", "B"):
                    r["texto"] = ""
        self._registrar(estimar_tokens(sistema + usuario),
                        estimar_tokens(json.dumps(resposta, ensure_ascii=False)))
        return resposta

    def _responder(self, usuario, schema):
        m = re.search(r"\[\s*\{", usuario)
        itens = json.JSONDecoder().raw_decode(usuario[m.start():])[0] if m else []
        if "resumo" in schema["properties"]:                 # contexto do adaptador
            return {"resumo": "Vídeo de teste.", "falantes": "uma pessoa", "tom": "descontraído",
                    "termos": []}
        if "mudancas" in schema["properties"]:               # adaptador: muda só o que tem [PT]
            return {"mudancas": [{"id": i["id"], "texto": i["pt"].replace("[PT]", "[AD]")}
                                 for i in itens if not i.get("ctx") and "[PT]" in i["pt"]]}
        if "telas" in schema["properties"]:                  # revisor de tela: aprova tudo
            return {"telas": [{"id": i["id"], "texto": ""} for i in itens]}
        if "revisoes" in schema["properties"]:
            return {"revisoes": [
                {"id": i["id"],
                 "texto": (i["B"] or i["A"]) if self.modelo.endswith("-b") else (i["A"] or i["B"]),
                 "escolha": "B" if (self.modelo.endswith("-b") and i["B"]) or not i["A"] else "A",
                 "alerta": bool(i["A"] and i["B"] and len(i["A"]) > 2 * len(i["B"])),
                 "nota": ""} for i in itens]}
        if "legenda_atual" in usuario:
            return {"traducoes": [
                {"id": i["id"], "texto": i["legenda_atual"][: i["max_caracteres"]].rstrip()}
                for i in itens]}
        return {"traducoes": [{"id": i["id"], "texto": f"[PT] {i['texto']}"} for i in itens]}
