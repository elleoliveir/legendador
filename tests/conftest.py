import shutil
import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


@pytest.fixture
def projeto(tmp_path):
    """Cópia do projeto numa pasta temporária, com todos os modelos trocados pelo simulado."""
    destino = tmp_path / "projeto"
    shutil.copytree(RAIZ, destino, ignore=shutil.ignore_patterns(
        ".venv", ".git", "__pycache__", "trabalho", "saida", "resultados", "entrada", ".env"))
    cfg = yaml.safe_load((destino / "config.yaml").read_text(encoding="utf-8"))
    for chave in ("tradutor_ko", "tradutor_en"):
        cfg[chave] = {"provedor": "simulado", "modelo": "tradutor"}
    cfg["revisor"] = {"ativo": True, "provedor": "simulado", "modelo": "revisor", "tamanho_lote": 2}
    cfg["adaptador"] = {"ativo": True, "provedor": "simulado", "modelo": "adaptador", "tamanho_bloco": 3,
                        "sobreposicao": 1}
    cfg["video"]["modo"] = "nenhum"
    cfg["comparacao"]["provedores"] = {
        "alfa": {"provedor": "simulado", "modelo": "a", "preco_entrada": 1.0, "preco_saida": 2.0},
        "beta": {"provedor": "simulado", "modelo": "b-b", "preco_entrada": 0.1, "preco_saida": 0.2},
    }
    (destino / "config.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return destino
