#!/usr/bin/env python3
"""Coleta concursos do PCI Concursos, filtra pelo perfil e gera concursos.json."""
import json, re, sys, time, unicodedata
from datetime import date, datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

FONTES = {
    "centrooeste": "https://www.pciconcursos.com.br/concursos/centrooeste/",
    "nacional": "https://www.pciconcursos.com.br/concursos/nacional/",
}
INCLUIR_GOIAS_INTEIRO = False  # True = todo o estado, não só o Entorno
ENTORNO = """abadiania|agua fria de goias|aguas lindas|alexania|alto paraiso|alvorada do norte|
barro alto|cabeceiras|cavalcante|cidade ocidental|cocalzinho|corumba de goias|cristalina|
flores de goias|formosa|goianesia|luziania|mimoso de goias|niquelandia|novo gama|padre bernardo|
pirenopolis|planaltina|santo antonio do descoberto|sao joao d'alianca|simolandia|valparaiso|
vila boa|vila propicio""".replace("\n", "").split("|")
# Cargos que exigem outra formação específica
OUTRAS = r"medic|professor|docente|enferm|advogad|procurador|engenheir|arquitet|dentista|psicolog|veterinar|pedagog|mediador"
MESES = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()

HTTP = requests.Session()
HTTP.headers["User-Agent"] = "PainelConcursosPessoal/1.0 (uso pessoal, 1x ao dia)"


def norm(t):
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def baixar(url):
    r = HTTP.get(url, timeout=30)
    r.raise_for_status()
    time.sleep(1.5)  # gentileza com o servidor
    return BeautifulSoup(r.content, "html.parser")


def iso(d, m, a):
    try:
        return date(int(a), int(m), int(d)).isoformat()
    except ValueError:
        return None


def periodo(texto):
    """Entende '04 a 26/01/2027', '14/01 a 05/02/2027' e '11/01/2027'."""
    m = re.search(r"(?:(\d\d)(?:/(\d\d))?(?:/(\d{4}))?\s+a\s+)?(\d\d)/(\d\d)/(\d{4})", texto)
    if not m:
        return None, None
    d1, m1, a1, d2, m2, a2 = m.groups()
    inicio = None
    if d1:
        m1 = m1 or m2
        a1 = a1 or (int(a2) - 1 if int(m1) > int(m2) else a2)
        inicio = iso(d1, m1, a1)
    return inicio, iso(d2, m2, a2)


def datas_extenso(frase):
    """Datas como '26 de novembro de 2026'; o ano ausente vem da data seguinte."""
    achadas = re.findall(r"(\d{1,2})º? de (%s)(?: de (\d{4}))?" % "|".join(MESES), norm(frase))
    saida, ano = [], None
    for d, mes, a in reversed(achadas):
        ano = a or ano
        if ano:
            saida.insert(0, iso(d, MESES.index(mes) + 1, ano))
    return [x for x in saida if x]


def listar(fonte, url):
    pagina = baixar(url)
    for link in pagina.select('a[href*="/noticias/"][title]'):
        bloco = link.parent
        while bloco and len(bloco.select('a[href*="/noticias/"]')) == 1:
            texto = bloco.get_text("\n", strip=True)
            if re.search(r"\d\d/\d\d/\d{4}|Suspenso", texto):
                break
            bloco = bloco.parent
        else:
            continue  # link solto (menu, destaques)

        orgao = link.get_text(strip=True)
        linhas = [l for l in texto.split("\n") if l != orgao]
        uf = next((l for l in linhas if re.fullmatch(r"[A-Z]{2}", l)), "")
        titulo = link["title"]
        if fonte == "nacional":
            regiao = "Nacional"
        elif uf == "DF":
            regiao = "DF"
        elif uf == "GO" and any(c in norm(orgao + " " + titulo) for c in ENTORNO):
            regiao = "Entorno"
        elif uf == "GO" and INCLUIR_GOIAS_INTEIRO:
            regiao = "Goiás"
        else:
            continue

        nivel = next((i for i, l in enumerate(linhas)
                      if re.search(r"Superior|Médio|Técnico|Fundamental", l) and len(l) < 60), None)
        cargos = linhas[nivel - 1] if nivel else ""
        salario = re.search(r"R\$\s*([\d.]+,\d\d)(?!\s*por hora)", texto)
        inicio, fim = periodo(texto.replace("\n", " "))
        yield {
            "id": link["href"], "link": link["href"], "orgao": orgao, "titulo": titulo,
            "regiao": regiao, "cargos": cargos,
            "nivel": linhas[nivel] if nivel is not None else "",
            "salario": float(salario[1].replace(".", "").replace(",", ".")) if salario else None,
            "inicio": inicio, "fim": fim, "suspenso": "Suspenso" in texto,
        }


def detalhar(item):
    """Lê a notícia: isenção, prova, início das inscrições e cargos do perfil."""
    texto = baixar(item["link"]).get_text(" ", strip=True)
    h1 = texto.find(item["titulo"][:30], texto.find("Pesquisar"))
    texto = texto[max(h1, 0):]
    texto = re.split(r"Arredores|Ouça Podcast|Mais informações|Destaques:", texto)[0]

    d = {"isencao": None, "prova": None, "inicio_det": None}
    for frase in re.split(r"(?<=\.)\s+", texto):
        n, datas = norm(frase), datas_extenso(frase)
        if not datas:
            continue
        if "isenc" in n:
            d["isencao"] = d["isencao"] or datas[-1]
        elif re.search(r"inscric", n) and len(datas) > 1:
            d["inicio_det"] = d["inicio_det"] or datas[0]
        elif re.search(r"\bprovas?\b.*(previst|aplica|realiza|serao)|data d\w+ provas?", n):
            d["prova"] = d["prova"] or datas[0]
    n = norm(texto)
    d["farmacia"] = bool(re.search(r"farmaceutic|\bfarmacia\b", n))
    d["teletrabalho"] = bool(re.search(r"teletrabalho|trabalho remoto|home office|\bpgd\b", n))
    return d


def marcadores(item):
    cargos = norm(item["cargos"])
    tags = []
    if item["farmacia"] or "farmac" in cargos:
        tags.append("Farmácia")
    if re.search(r"saude|sanitari", cargos + " " + norm(item["orgao"])):
        tags.append("Saúde")
    if "analista" in cargos:
        tags.append("Analista")
    if "Superior" in item["nivel"]:
        tags.append("Nível Superior")
    so_outras = cargos and all(re.search(OUTRAS, c) for c in cargos.split(","))
    if so_outras and "Farmácia" not in tags:
        return []
    return tags


def main():
    try:
        with open("concursos.json", encoding="utf-8") as f:
            antigos = {c["id"]: c for c in json.load(f)["concursos"]}
    except (OSError, ValueError, KeyError):
        antigos = {}

    hoje = date.today()
    resultado = {}
    for fonte, url in FONTES.items():
        itens = list(listar(fonte, url))
        print(f"{fonte}: {len(itens)} itens na região", file=sys.stderr)
        if fonte == "centrooeste" and not itens:
            sys.exit("Nada lido: o site mudou ou bloqueou. concursos.json foi mantido.")
        for item in itens:
            if not re.search(r"Superior", item["nivel"]):
                continue
            if item["fim"] and item["fim"] < hoje.isoformat():
                continue
            velho = antigos.get(item["id"], {})
            recente = velho.get("lido_em", "") > (hoje - timedelta(days=3)).isoformat()
            campos = ("isencao", "prova", "inicio_det", "farmacia", "teletrabalho", "lido_em")
            if recente and velho.get("fim") == item["fim"]:
                item.update({k: velho.get(k) for k in campos})
            else:
                try:
                    item.update(detalhar(item), lido_em=hoje.isoformat())
                except requests.RequestException as e:
                    print(f"Falha em {item['link']}: {e}", file=sys.stderr)
                    item.update({k: velho.get(k) for k in campos})
            item["inicio"] = item["inicio"] or item.get("inicio_det")
            item["tags"] = marcadores(item)
            if item["tags"]:
                resultado[item["id"]] = item

    saida = {"atualizado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "concursos": list(resultado.values())}
    with open("concursos.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=1)
    print(f"{len(resultado)} concursos salvos", file=sys.stderr)


if __name__ == "__main__":
    main()
