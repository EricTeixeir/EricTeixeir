"""
Gera hero.svg: o topo do perfil (gráfico de contribuições + card sobre.json +
tecnologias) como UMA imagem, com a escultura do FormFlux se formando ao fundo.

Por que uma imagem só: o GitHub remove `<style>` e atributos `style` do
markdown, então não existe camada nem fundo atrás do README. A única superfície
onde dá para sobrepor elementos é o interior de um SVG — daí tudo que precisa
ficar sobre a escultura ser desenhado aqui dentro.

Este script NÃO substitui render_heatmap_svg.py nem make_info_card.py: ele os
importa e reaproveita as funções puras (build_weeks, month_labels, build_rows)
e as constantes de cor/layout. Os dois continuam gerando seus arquivos como
antes, então se este aqui falhar o perfil não perde o que já tinha.

O desenho é refeito (em vez de aninhar os SVGs prontos) por um motivo concreto:
o card original tem fundo opaco, e opacidade é justamente o que faz a escultura
aparecer. Conteúdo e layout continuam vindo dos módulos originais.

Só biblioteca padrão: roda no CI sem instalar nada além do que o workflow já usa.

Uso:
    python scripts/render_hero_svg.py [--frames DIR] [--icons DIR] [--out ARQ]
                                      [--static] [--shift PX]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

RAIZ = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent

# ----------------------------------------------------------------- aparência
# Largura da área de conteúdo do README no GitHub. Ir além não aumenta nada:
# o navegador só encolhe a imagem para caber no container.
CANVAS_W = 860
# A grade de contribuições tem largura fixa (53 semanas), herdada do gerador
# original. Com o canvas mais largo ela precisa ser centralizada.
HEAT_NATIVE_W = 780

PAD_TOP = 26
PAD_BOTTOM = 30
GAP_AFTER_HEAT = 30
GAP_AFTER_CARD = 42

# Fundo opaco próprio. Sem ele, baixar a opacidade da escultura revelaria a
# página por trás — e o GitHub tem tema claro e escuro, o que daria dois
# resultados completamente diferentes. Com o fundo, o hero fica igual nos dois.
BASE_BG = "#0d1117"

# Opacidade da escultura, aplicada antes do véu.
ROSE_OPACITY = 0.87
# Véu escuro sobre a escultura inteira. É o teto da presença dela: mesmo a 87%,
# o que se vê é 0.87 * (1 - SCRIM).
SCRIM = 0.45
# Fundo do card sobre.json. Menor = escultura mais visível através do texto.
CARD_BG_OPACITY = 0.85
# Células sem contribuição. 1.0 = grade idêntica ao heatmap original.
EMPTY_CELL_OPACITY = 1.0
# Painel atrás das tecnologias. 0 = sem quadro nenhum (nem borda).
PANEL_OPACITY = 0.0

PANEL_MARGIN = 24
PANEL_FILL = "#0d1117"
PANEL_STROKE = "#30363d"

ICON_SIZE = 30
# O vão precisa ser maior que 2*CHIP_PAD, senão as plaquinhas se encostam e o
# conjunto vira uma barra contínua em vez de ícones individuais.
ICON_GAP = 18
ICON_ROW_GAP = 16
CHIP_PAD = 6
CHIP_ESTILOS = {"sutil": ("#ffffff", 0.10), "claro": ("#e6edf3", 0.92)}

TEXT = "#e6edf3"
TEXT_DIM = "#8b949e"
HEAD = "#58a6ff"
PROMPT = "#7ee787"

# Animação de formação. O passo precisa ser menor que o dissolve, senão cada
# pose "assenta" antes da próxima entrar e a transição vira degrau visível.
FRAME_STEP = 0.17
FRAME_FADE = 0.28

# Proporção do render do FormFlux (1080x1920), igual em todos os episódios.
SRC_ASPECT = 1080 / 1920
# Deslocamento vertical da escultura. Negativo sobe. Sem isso a flor fica no
# meio do canvas e a faixa do gráfico, no topo, cai numa área preta.
SHIFT_Y = -300

SECOES = [
    (
        "Desenvolvimento",
        ["html5", "css3", "javascript", "typescript", "nodejs", "react", "nextjs",
         "vuejs", "nuxtjs", "tailwindcss", "vitest", "pm2", "redis", "swagger"],
    ),
    ("Banco de Dados", ["mysql", "postgresql", "supabase"]),
    (
        "Infraestrutura / DevOps / Observabilidade / Segurança",
        ["docker", "nginx", "git", "github", "linux", "windows8", "grafana",
         "loki", "alloy", "prometheus", "crowdsec", "powershell", "zabbix"],
    ),
]


# ------------------------------------------------------------------ helpers
def _importar_originais():
    """Importa os geradores existentes sem executá-los.

    Ambos protegem a escrita de arquivo com `if __name__ == "__main__"`, então
    importar é seguro: só constantes e funções entram na memória.
    """
    sys.path.insert(0, str(SCRIPTS))
    import make_info_card as card
    import render_heatmap_svg as heat

    return heat, card


def _sem_preambulo(svg: str) -> str:
    svg = re.sub(r"<\?xml.*?\?>", "", svg, flags=re.S)
    svg = re.sub(r"<!DOCTYPE.*?>", "", svg, flags=re.S)
    return re.sub(r"<!--.*?-->", "", svg, flags=re.S)


def _prefixar(svg: str, prefixo: str) -> str:
    """Prefixa ids e classes do ícone.

    Sem isso, dois ícones que usem `id="a"` para gradientes diferentes colidem
    e um deles sai com a cor do outro. Vários dos ícones usados têm ids, e o
    crowdsec ainda traz um <style> com classes próprias.
    """
    for ident in sorted(set(re.findall(r'id="([^"]+)"', svg)), key=len, reverse=True):
        novo = f"{prefixo}{ident}"
        svg = svg.replace(f'id="{ident}"', f'id="{novo}"')
        svg = svg.replace(f"url(#{ident})", f"url(#{novo})")
        svg = svg.replace(f'href="#{ident}"', f'href="#{novo}"')

    classes = set()
    for attr in re.findall(r'class="([^"]+)"', svg):
        classes.update(attr.split())
    for cls in sorted(classes, key=len, reverse=True):
        svg = re.sub(rf"\.{re.escape(cls)}\b", f".{prefixo}{cls}", svg)
        svg = re.sub(rf'(class="[^"]*?)\b{re.escape(cls)}\b', rf"\1{prefixo}{cls}", svg)
    return svg


def inline_icon(caminho: Path, x: int, y: int, tam: int, prefixo: str) -> str:
    """Devolve o ícone como <svg> aninhado, reposicionado e normalizado."""
    svg = _sem_preambulo(caminho.read_text(encoding="utf-8"))
    abertura = re.search(r"<svg[^>]*>", svg, flags=re.S)
    if not abertura:
        raise ValueError(f"{caminho.name}: não parece um SVG")

    vb = re.search(r'viewBox="([^"]+)"', abertura.group(0))
    if not vb:
        raise ValueError(f"{caminho.name}: sem viewBox, não dá para escalar com segurança")

    interior = _prefixar(svg[abertura.end(): svg.rindex("</svg>")], prefixo)

    # Atributos de pintura declarados na tag raiz precisam viajar junto. O
    # simpleicons põe fill="#RRGGBB" no <svg> e deixa o <path> sem cor —
    # descartar a raiz sem copiá-los faz o ícone virar preto.
    herdados = ""
    for attr in ("fill", "stroke", "color", "opacity", "fill-opacity"):
        achado = re.search(rf'\b{attr}="([^"]*)"', abertura.group(0))
        if achado:
            herdados += f' {attr}="{achado.group(1)}"'

    return (
        f'<svg x="{x}" y="{y}" width="{tam}" height="{tam}" '
        f'viewBox="{vb.group(1)}" overflow="visible"{herdados}>{interior}</svg>'
    )


def frames_base64(pasta: Path) -> list[str]:
    """Lê os frames já comprimidos, em ordem cronológica.

    Os nomes têm índice de três dígitos com zero à esquerda, então a ordenação
    alfabética coincide com a cronológica.
    """
    arquivos = sorted(pasta.glob("*.jpg"))
    if not arquivos:
        raise SystemExit(f"ERRO: nenhum frame .jpg em {pasta}")
    return [base64.b64encode(f.read_bytes()).decode("ascii") for f in arquivos]


# ------------------------------------------------------------------ seções
def desenha_escultura(frames: list[str], altura: int, shift_y: int) -> list[str]:
    """Camada de fundo: cada pose entra por cima da anterior, montando a flor.

    As poses são opacas, então um dissolve sobre o outro já dá a leitura de
    "se formando" sem máscara nem filtro — recursos cujo suporte eu não
    conseguiria garantir no renderizador do GitHub.

    shift_y negativo sobe a escultura; a altura é recalculada para que a imagem
    continue cobrindo até o rodapé. O excedente de largura é cortado nas
    laterais, que no render original são quase pretas.
    """
    h = altura - shift_y
    w = h * SRC_ASPECT
    x = (CANVAS_W - w) / 2

    partes = [f'<g clip-path="url(#hero-clip)" opacity="{ROSE_OPACITY}">']
    for i, dados in enumerate(frames):
        # A primeira pose fica sempre visível: serve de base e evita o piscar
        # de um quadro vazio antes da primeira animação começar.
        estilo = (
            "" if i == 0
            else f' class="h-frame" style="animation-delay:{i * FRAME_STEP:.2f}s"'
        )
        partes.append(
            f'<image x="{x:.1f}" y="{shift_y}" width="{w:.1f}" height="{h}"'
            f' preserveAspectRatio="none"{estilo}'
            f' href="data:image/jpeg;base64,{dados}"/>'
        )
    partes.append("</g>")
    partes.append(
        f'<rect width="{CANVAS_W}" height="{altura}" fill="{BASE_BG}" fill-opacity="{SCRIM}"/>'
    )
    return partes


def desenha_heatmap(heat, dados: dict, topo: int) -> tuple[list[str], int]:
    """Replica a grade do render_heatmap_svg.py deslocada em Y."""
    semanas = heat.build_weeks(dados["days"])
    partes: list[str] = []

    for wi, nome in heat.month_labels(semanas):
        x = heat.LEFT_PAD + wi * heat.STEP
        partes.append(
            f'<text x="{x}" y="{topo + heat.TOP_PAD}" fill="{TEXT_DIM}" font-size="10">{nome}</text>'
        )

    y0 = topo + heat.TOP_PAD + heat.MONTH_LABEL_H
    for wi, semana in enumerate(semanas):
        for di, dia in enumerate(semana):
            if not dia["date"]:
                continue
            x = heat.LEFT_PAD + wi * heat.STEP
            y = y0 + di * heat.STEP
            nivel = min(dia["level"], len(heat.PALETTE) - 1)
            atraso = wi * heat.COL_T + di * heat.ROW_T
            opac = (
                f' fill-opacity="{EMPTY_CELL_OPACITY}"'
                if nivel == 0 and EMPTY_CELL_OPACITY < 1 else ""
            )
            titulo = (
                f'{dia["count"]} contributions on {dia["date"]}'
                if dia["count"] else f'No contributions on {dia["date"]}'
            )
            partes.append(
                f'<rect class="h-cell h-lvl{nivel}" x="{x}" y="{y}" '
                f'width="{heat.CELL}" height="{heat.CELL}" rx="2" ry="2" '
                f'fill="{heat.PALETTE[nivel]}"{opac} '
                f'style="animation-delay:{atraso:.3f}s">'
                f"<title>{xml_escape(titulo)}</title></rect>"
            )

    legenda_y = y0 + 7 * heat.STEP + 18
    partes.append(
        f'<text x="{heat.LEFT_PAD}" y="{legenda_y}" fill="{TEXT_DIM}" font-size="10">Less</text>'
    )
    lx = heat.LEFT_PAD + 32
    for i, cor in enumerate(heat.PALETTE):
        partes.append(
            f'<rect x="{lx + i * (heat.CELL + 3)}" y="{legenda_y - 9}" '
            f'width="{heat.CELL}" height="{heat.CELL}" rx="2" fill="{cor}"/>'
        )
    partes.append(
        f'<text x="{lx + len(heat.PALETTE) * (heat.CELL + 3) + 4}" y="{legenda_y}" '
        f'fill="{TEXT_DIM}" font-size="10">More</text>'
    )

    stats = (
        f'{dados["total_contributions"]:,} contributions in the last year'
        f'   ·   current streak {dados["current_streak"]}d'
        f'   ·   longest streak {dados["longest_streak"]}d'
    )
    partes.append(
        f'<text x="{heat.LEFT_PAD}" y="{legenda_y + 20}" fill="#c9d1d9" font-size="11">{stats}</text>'
    )
    return partes, legenda_y + 20 + 10


def desenha_card(card, topo: int) -> tuple[list[str], int]:
    """Redesenha o card do make_info_card com fundo translúcido."""
    linhas = card.build_rows()
    x0 = (CANVAS_W - card.WIDTH) // 2

    altura = card.PAD_TOP + card.TITLEBAR_H
    for linha in linhas:
        if linha[0] == "blank":
            altura += card.BLANK_H
        elif linha[0] == "name":
            altura += card.LINE_H * 2
        else:
            altura += card.LINE_H
        if linha[0] == "prompt":
            altura += card.PARA_GAP
    altura += 20

    topo_barra = min(1.0, CARD_BG_OPACITY + 0.18)
    partes = [
        f'<rect x="{x0 + 0.5}" y="{topo + 0.5}" width="{card.WIDTH - 1}" height="{altura - 1}" '
        f'rx="6" fill="{card.BG}" fill-opacity="{CARD_BG_OPACITY}" stroke="{card.BORDER}"/>',
        f'<rect x="{x0 + 0.5}" y="{topo + 0.5}" width="{card.WIDTH - 1}" height="{card.TITLEBAR_H}" '
        f'rx="6" fill="{card.TITLE_BAR}" fill-opacity="{topo_barra}"/>',
        f'<rect x="{x0 + 0.5}" y="{topo + 20}" width="{card.WIDTH - 1}" height="9" '
        f'fill="{card.TITLE_BAR}" fill-opacity="{topo_barra}"/>',
        f'<line x1="{x0 + 0.5}" y1="{topo + card.TITLEBAR_H + 0.5}" '
        f'x2="{x0 + card.WIDTH - 0.5}" y2="{topo + card.TITLEBAR_H + 0.5}" stroke="{card.BORDER}"/>',
        f'<text x="{x0 + 14}" y="{topo + 18}" fill="{TEXT_DIM}" font-size="11">eric@{card.HOST}</text>',
        f'<text x="{x0 + card.WIDTH / 2}" y="{topo + 18}" fill="{TEXT_DIM}" font-size="11" '
        f'text-anchor="middle">~ sobre.json</text>',
    ]

    y = topo + card.PAD_TOP + card.TITLEBAR_H
    atraso = 0.08
    for linha in linhas:
        tipo = linha[0]
        if tipo == "blank":
            y += card.BLANK_H
            continue
        y += card.LINE_H
        if tipo == "prompt":
            _, cmd = linha
            partes.append(
                f'<g class="h-line" style="animation-delay:{atraso:.2f}s">'
                f'<text x="{x0 + card.PAD_X}" y="{y}" fill="{PROMPT}" font-size="13">eric@{card.HOST}</text>'
                f'<text x="{x0 + card.PAD_X + 78}" y="{y}" fill="{TEXT_DIM}" font-size="13">'
                f"~ $ {xml_escape(cmd)}</text></g>"
            )
            y += card.PARA_GAP
        elif tipo == "name":
            _, nome, titulo = linha
            partes.append(
                f'<g class="h-line" style="animation-delay:{atraso:.2f}s">'
                f'<text x="{x0 + card.PAD_X}" y="{y}" fill="{card.ACCENT}" font-size="16" '
                f'font-weight="700">{xml_escape(nome)}</text></g>'
            )
            y += card.LINE_H
            partes.append(
                f'<g class="h-line" style="animation-delay:{atraso + 0.05:.2f}s">'
                f'<text x="{x0 + card.PAD_X}" y="{y}" fill="{card.VAL_COLOR}" font-size="13">'
                f"{xml_escape(titulo)}</text></g>"
            )
        else:
            _, indent, segmentos = linha
            x = x0 + card.PAD_X + indent * card.INDENT_W
            tspans = "".join(
                f'<tspan fill="{cor}">{xml_escape(txt)}</tspan>'
                for txt, cor in segmentos if txt
            )
            partes.append(
                f'<g class="h-line" style="animation-delay:{atraso:.2f}s">'
                f'<text x="{x}" y="{y}" font-size="13">{tspans}</text></g>'
            )
        atraso += 0.035

    return partes, topo + altura


def desenha_tecnologias(icons_dir: Path, topo: int, chips: str) -> tuple[list[str], int]:
    """Bloco de tecnologias. `chips` controla a plaquinha atrás de cada ícone."""
    # Primeira passada: descobrir as posições, para o painel poder ser emitido
    # antes (ou seja, atrás) e já com a altura certa.
    linhas: list[tuple[str, int, list[str]]] = []
    y = topo + 30
    for secao, nomes in SECOES:
        linhas.append((secao, y, nomes))
        y += 16 + ICON_SIZE + ICON_ROW_GAP + 14
    fundo = y - ICON_ROW_GAP

    partes: list[str] = []
    # Opacidade zero significa "sem quadro": a borda também não é desenhada,
    # senão sobraria uma moldura flutuando sem nada dentro.
    if PANEL_OPACITY > 0:
        partes.append(
            f'<rect x="{PANEL_MARGIN}" y="{topo - 26}" '
            f'width="{CANVAS_W - 2 * PANEL_MARGIN}" height="{fundo - topo + 40}" '
            f'rx="10" fill="{PANEL_FILL}" fill-opacity="{PANEL_OPACITY}" '
            f'stroke="{PANEL_STROKE}" stroke-opacity="0.7"/>'
        )

    partes.append(
        f'<text x="{CANVAS_W / 2}" y="{topo}" fill="{HEAD}" font-size="17" '
        f'font-weight="700" text-anchor="middle">Tecnologias</text>'
    )

    # Contador global: dois ícones com o mesmo índice local e as mesmas três
    # primeiras letras gerariam o mesmo prefixo e seus gradientes colidiriam.
    seq = 0
    for secao, y_secao, nomes in linhas:
        partes.append(
            f'<text x="{CANVAS_W / 2}" y="{y_secao}" fill="{TEXT}" font-size="12" '
            f'text-anchor="middle">{xml_escape(secao)}</text>'
        )
        y_icones = y_secao + 16
        largura = len(nomes) * ICON_SIZE + (len(nomes) - 1) * ICON_GAP
        x = (CANVAS_W - largura) / 2

        for nome in nomes:
            caminho = icons_dir / f"{nome}.svg"
            if not caminho.exists():
                raise SystemExit(f"ERRO: ícone ausente: {caminho}")
            if chips in CHIP_ESTILOS:
                cor, opac = CHIP_ESTILOS[chips]
                partes.append(
                    f'<rect x="{round(x) - CHIP_PAD}" y="{y_icones - CHIP_PAD}" '
                    f'width="{ICON_SIZE + 2 * CHIP_PAD}" height="{ICON_SIZE + 2 * CHIP_PAD}" '
                    f'rx="8" fill="{cor}" fill-opacity="{opac}"/>'
                )
            partes.append(inline_icon(caminho, round(x), y_icones, ICON_SIZE, f"ic{seq}-"))
            seq += 1
            x += ICON_SIZE + ICON_GAP

    return partes, fundo + 14


# -------------------------------------------------------------------- saída
def montar(heat, card, dados, frames, icons_dir, static=False,
           shift_y=SHIFT_Y, chips="nenhum") -> str:
    heat_partes, pos = desenha_heatmap(heat, dados, PAD_TOP + 24)
    card_partes, pos = desenha_card(card, pos + GAP_AFTER_HEAT)
    tech_partes, pos = desenha_tecnologias(icons_dir, pos + GAP_AFTER_CARD, chips)
    altura = round(pos + PAD_BOTTOM)

    if static:
        # Modo de conferência: estado final, sem animação. Existe porque
        # navegador headless com arquivo pesado tira o screenshot antes de as
        # animações rodarem — o que faz um SVG correto parecer quebrado. As
        # cores finais já vêm do atributo `fill`, então basta revelar.
        css = ["  .h-frame, .h-line, .h-cell { opacity: 1; }"]
    else:
        css = [
            f"  .h-frame {{ opacity: 0; animation: h-fade {FRAME_FADE:.2f}s ease-out forwards; }}",
            "  @keyframes h-fade { to { opacity: 1; } }",
            "  .h-line { opacity: 0; transform-box: fill-box; transform-origin: left;"
            " animation: h-slide 0.35s ease-out forwards; }",
            "  @keyframes h-slide { from { opacity: 0; transform: translateX(-8px); }"
            " to { opacity: 1; transform: translateX(0); } }",
            "  .h-cell { opacity: 0; transform-box: fill-box; transform-origin: center; }",
        ]
        for lvl, cor in enumerate(heat.PALETTE):
            css.append(
                f"  .h-lvl{lvl} {{ animation: h-reveal{lvl} {heat.CELL_DUR}s"
                f" cubic-bezier(.2,.8,.2,1) forwards; }}"
            )
            css.append(
                f"  @keyframes h-reveal{lvl} {{\n"
                f"    0%   {{ opacity: 0; transform: translate(-6px,-6px) scale(.4); fill: {heat.FLASH}; }}\n"
                f"    55%  {{ opacity: 1; transform: none; fill: {heat.FLASH}; }}\n"
                f"    100% {{ opacity: 1; transform: none; fill: {cor}; }}\n"
                f"  }}"
            )

    out = [
        f'<svg width="{CANVAS_W}" height="{altura}" viewBox="0 0 {CANVAS_W} {altura}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="Perfil de Eric Teixeira: grafico de contribuicoes, cartao sobre.json '
        f'e tecnologias, sobre uma escultura formada por codigo" '
        f'font-family="ui-monospace, SFMono-Regular, Consolas, monospace">',
        f'<defs><clipPath id="hero-clip">'
        f'<rect width="{CANVAS_W}" height="{altura}" rx="8"/></clipPath></defs>',
        "<style>\n" + "\n".join(css) + "\n</style>",
        f'<rect width="{CANVAS_W}" height="{altura}" rx="8" fill="{BASE_BG}"/>',
    ]
    out += desenha_escultura(frames, altura, shift_y)

    # Cabeçalho e grade compartilham o sistema de coordenadas do gerador
    # original (largura fixa de 53 semanas), então viajam juntos para o centro.
    deslocamento = (CANVAS_W - HEAT_NATIVE_W) // 2
    out.append(f'<g transform="translate({deslocamento},0)">')
    out.append(
        f'<text x="{heat.LEFT_PAD}" y="{PAD_TOP}" fill="{PROMPT}" font-size="13">'
        f'eric@github <tspan fill="{TEXT_DIM}">~ $ ./contributions.sh</tspan></text>'
    )
    out += heat_partes
    out.append("</g>")

    out += card_partes + tech_partes
    out.append("</svg>")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=RAIZ / "data" / "contributions.json")
    ap.add_argument("--frames", type=Path, default=RAIZ / "assets" / "frames")
    ap.add_argument("--icons", type=Path, default=RAIZ / "assets" / "icons")
    ap.add_argument("--out", type=Path, default=RAIZ / "hero.svg")
    ap.add_argument("--static", action="store_true",
                    help="estado final sem animação, para conferir em screenshot")
    ap.add_argument("--shift", type=int, default=SHIFT_Y,
                    help="deslocamento vertical da escultura; negativo sobe (padrão: %(default)s)")
    ap.add_argument("--chips", choices=["nenhum", "sutil", "claro"], default="nenhum",
                    help="plaquinha atrás de cada ícone (padrão: %(default)s)")
    args = ap.parse_args()

    heat, card = _importar_originais()

    if not args.data.exists():
        raise SystemExit(f"ERRO: não achei {args.data}")
    dados = json.loads(args.data.read_text(encoding="utf-8"))

    svg = montar(heat, card, dados, frames_base64(args.frames), args.icons,
                 args.static, args.shift, args.chips)
    args.out.write_text(svg, encoding="utf-8")
    print(f"Wrote {args.out.name} ({len(svg)/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
