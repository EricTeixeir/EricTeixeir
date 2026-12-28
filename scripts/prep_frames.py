"""
Comprime as poses de um episódio do FormFlux para embutir no hero.svg.

Roda SÓ LOCALMENTE, quando se quer trocar a escultura ou mexer na suavidade da
animação. O workflow diário não executa este script — ele consome os .jpg que
este aqui deixou versionados em assets/frames/. Por isso Pillow não entra em
scripts/requirements.txt: o CI não precisa dele.

Os PNGs crus do FormFlux (1080x1920, ~2 MB cada) são grandes demais para virar
base64 dentro de um SVG que o GitHub serve a cada visita. Aqui eles viram JPEG
reduzido: a imagem é quase toda preta com brilho colorido, caso em que o JPEG
comprime muito bem, e os artefatos no escuro ficam escondidos sob o véu que o
hero desenha por cima.

Resolução é a moeda de troca. Como a escultura fica atrás do véu, reduzir a
largura custa pouco visualmente e devolve orçamento para MAIS poses — que é o
que de fato faz a animação parecer suave.

Pré-requisito: pip install pillow

Uso:
    python scripts/prep_frames.py bouquet --src C:/.../formflux/out --ate 12.0
"""

import argparse
import re
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    sys.exit("ERRO: este script precisa do Pillow (pip install pillow)")

RAIZ = Path(__file__).resolve().parent.parent


def poses_ordenadas(src: Path, episodio: str) -> list[tuple[float, Path]]:
    """Lista (tempo, caminho) em ordem CRONOLÓGICA.

    A ordenação precisa ser numérica, não alfabética: o render.py nomeia os
    arquivos com o tempo formatado, e em texto "10.00" vem antes de "9.00".
    """
    padrao = re.compile(rf"^{re.escape(episodio)}_(\d+\.\d+)\.png$")
    achados = []
    for caminho in src.glob(f"{episodio}_*.png"):
        m = padrao.match(caminho.name)
        if m:
            achados.append((float(m.group(1)), caminho))
    return sorted(achados, key=lambda par: par[0])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("episodio", help="nome do episódio (bouquet, rose, butterfly...)")
    ap.add_argument("--src", type=Path, required=True, help="pasta out/ do formflux")
    ap.add_argument("--dest", type=Path, default=RAIZ / "assets" / "frames")
    ap.add_argument("--width", type=int, default=340)
    ap.add_argument("--quality", type=int, default=70)
    # Depois do clímax a escultura começa a se desfazer. Incluir essas poses
    # faria a animação terminar desmontando, que é o oposto de "se formando".
    ap.add_argument("--desde", type=float, default=0.0)
    ap.add_argument("--ate", type=float, default=float("inf"))
    args = ap.parse_args()

    poses = [
        par for par in poses_ordenadas(args.src, args.episodio)
        if args.desde <= par[0] <= args.ate
    ]
    if not poses:
        return print(f"ERRO: nenhum {args.episodio}_*.png em {args.src}", file=sys.stderr) or 1

    args.dest.mkdir(parents=True, exist_ok=True)
    for antigo in args.dest.glob("*.jpg"):
        antigo.unlink()  # sobras de outra execução desalinhariam a sequência

    total = 0
    for i, (_, origem) in enumerate(poses):
        with Image.open(origem) as im:
            im = im.convert("RGB")
            altura = round(im.height * args.width / im.width)
            im = im.resize((args.width, altura), Image.LANCZOS)
            alvo = args.dest / f"{args.episodio}_{i:03d}.jpg"
            im.save(alvo, "JPEG", quality=args.quality, optimize=True, progressive=True)
        total += alvo.stat().st_size

    print(f"{len(poses)} poses de {poses[0][0]:.2f}s a {poses[-1][0]:.2f}s -> {args.dest}")
    print(f"  {args.width}px  q{args.quality}")
    print(f"  total JPEG      {total/1024:7.1f} KB")
    print(f"  dentro do SVG   {total*4/3/1024:7.1f} KB (base64)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
