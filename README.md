# penplotter

Christmas cards for the pen plotter: A5 landscape (210 x 148 mm), folded at x = 105 mm to A6.

- `cards/*-a5.svg`: one file per card, single pen, full-size page. Plot at 100 %, no fit-to-page.
- `cards/80x113/`: the same art on an 80 x 113 mm page, for a plotter that only takes that size.
- `cards/alignment-test-a5.svg`: corners of the 80 x 113 mm print area, 12.5 mm from the fold and right edge, 17.5 mm from top and bottom.
- `cards/preview.png`: simulated with a 0.5 mm pen.

The generated `cards/` folder is not in this repository. Build it from the source PDFs (needs poppler, `pip install vpype`):

    python3 make_cards.py cards path/to/*.pdf
