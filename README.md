# penplotter

Christmas cards for the pen plotter: A5 landscape (210 x 148 mm), folded at x = 105 mm to A6.

- `cards/*-a5.svg`: one file per card, single pen, full-size page. Plot at 100 %, no fit-to-page.
- `cards/alignment-test-a5.svg`: corner marks 5 mm in from the paper edges, and fold ticks. Plot on scrap first.
- `cards/preview.png`: simulated with a 0.5 mm pen. The red line is the fold and is not plotted.

The generated `cards/` folder is not in this repository. Build it from the source PDFs (needs poppler, `pip install vpype`):

    python3 make_cards.py cards path/to/*.pdf
