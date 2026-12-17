"""
Monitor de licitações do PNCP.

Consulta a busca do pncp.gov.br com os mesmos filtros da tela de editais
(palavra-chave, status "Recebendo proposta", UF) e envia por e-mail
somente os editais que ainda não foram enviados antes.

Configuração por variáveis de ambiente (no GitHub ficam em Settings > Secrets):
  SMTP_USER      conta Gmail que envia (ex.: robo.licitacoes@gmail.com)
  SMTP_PASS      senha de app do Gmail (16 letras, não é a senha normal)
  EMAIL_DESTINO  quem recebe (padrão: paulosfurlan@gmail.com)
"""

import json
import os
import smtplib
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

# ---------------- CONFIGURAÇÃO DA BUSCA ----------------
PALAVRAS_CHAVE = ["jornal"]          # pode adicionar mais: ["jornal", "publicação legal"]
UFS = ["PR"]                         # ex.: ["PR", "SC"]
STATUS = "recebendo_proposta"        # "A Receber/Recebendo Proposta"
EMAIL_DESTINO = os.environ.get("EMAIL_DESTINO") or "paulosfurlan@gmail.com"
# -------------------------------------------------------

API = "https://pncp.gov.br/api/search/"
ARQUIVO_VISTOS = Path(__file__).with_name("vistos.json")
TAM_PAGINA = 50


def buscar(palavra):
    """Retorna todos os editais da busca, percorrendo as páginas."""
    resultados, pagina = [], 1
    while True:
        params = {
            "q": palavra,
            "tipos_documento": "edital",
            "ordenacao": "-data",
            "pagina": pagina,
            "tam_pagina": TAM_PAGINA,
            "status": STATUS,
            "ufs": ",".join(UFS),
        }
        url = API + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": "monitor-licitacoes/1.0"})
        for tentativa in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    dados = json.load(r)
                break
            except Exception as e:
                if tentativa == 2:
                    raise
                print(f"Falha na consulta ({e}), tentando de novo...")
                time.sleep(5)
        itens = dados.get("items", [])
        resultados.extend(itens)
        total = dados.get("total", 0)
        if not itens or len(resultados) >= total:
            return resultados
        pagina += 1


def link_edital(item):
    # item_url vem como /compras/CNPJ/ANO/SEQ; a página pública é /app/editais/CNPJ/ANO/SEQ
    partes = item.get("item_url", "").strip("/").split("/")
    if len(partes) == 4:
        return f"https://pncp.gov.br/app/editais/{partes[1]}/{partes[2]}/{partes[3]}"
    return "https://pncp.gov.br/app/editais"


def data_br(valor):
    if not valor:
        return "não informado"
    try:
        return datetime.fromisoformat(valor[:16]).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return valor


def moeda(valor):
    if valor in (None, ""):
        return "sigiloso / não informado"
    return "R$ " + f"{float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def montar_html(novos):
    blocos = []
    for it in novos:
        blocos.append(f"""
        <div style="border:1px solid #ddd;border-radius:6px;padding:12px;margin-bottom:12px;font-family:Arial,sans-serif">
          <div style="font-size:16px;font-weight:bold">{it.get('orgao_nome','')} ({it.get('municipio_nome','')}/{it.get('uf','')})</div>
          <div style="color:#555;margin:4px 0">{it.get('title','')} | {it.get('modalidade_licitacao_nome','')}</div>
          <div style="margin:8px 0">{it.get('description','')}</div>
          <div><b>Valor estimado:</b> {moeda(it.get('valor_total_estimado'))}</div>
          <div><b>Recebimento de propostas:</b> {data_br(it.get('data_inicio_vigencia'))} até {data_br(it.get('data_fim_vigencia'))}</div>
          <div><b>Publicado no PNCP:</b> {data_br(it.get('data_publicacao_pncp'))}</div>
          <div style="margin-top:8px"><a href="{link_edital(it)}">Abrir edital no PNCP</a></div>
        </div>""")
    filtros = f"Palavra-chave: {', '.join(PALAVRAS_CHAVE)} | UF: {', '.join(UFS)} | Status: recebendo proposta"
    return f"""<html><body>
      <p style="font-family:Arial,sans-serif">{len(novos)} novo(s) edital(is) encontrado(s).<br>
      <span style="color:#777;font-size:12px">{filtros}</span></p>
      {''.join(blocos)}
    </body></html>"""


def enviar_email(novos):
    usuario = os.environ.get("SMTP_USER") or "paulosfurlan@gmail.com"
    senha = os.environ["SMTP_PASS"].replace(" ", "").strip()
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[PNCP] {len(novos)} novo(s) edital(is): {', '.join(PALAVRAS_CHAVE)} / {', '.join(UFS)}"
    msg["From"] = usuario
    msg["To"] = EMAIL_DESTINO
    msg.attach(MIMEText(montar_html(novos), "html", "utf-8"))
    host = os.environ.get("SMTP_HOST") or "smtp.gmail.com"
    porta = int(os.environ.get("SMTP_PORT") or 465)
    with smtplib.SMTP_SSL(host, porta) as s:
        s.login(usuario, senha)
        s.sendmail(usuario, [e.strip() for e in EMAIL_DESTINO.split(",")], msg.as_string())


def main():
    vistos = set(json.loads(ARQUIVO_VISTOS.read_text())) if ARQUIVO_VISTOS.exists() else set()

    encontrados = {}
    for palavra in PALAVRAS_CHAVE:
        for item in buscar(palavra):
            chave = item.get("numero_controle_pncp") or item.get("id")
            encontrados[chave] = item

    novos = [it for chave, it in encontrados.items() if chave not in vistos]
    print(f"{len(encontrados)} editais abertos, {len(novos)} novos.")

    if novos:
        enviar_email(novos)
        print(f"E-mail enviado para {EMAIL_DESTINO}.")
        vistos.update(encontrados.keys())
        ARQUIVO_VISTOS.write_text(json.dumps(sorted(vistos), indent=0))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERRO: {e}")
        sys.exit(1)
