# School matching and OCR review

The recorded Sinhala voice case lost the word for “primary” during transcription. A close match requires teacher confirmation when the type is absent. An offline replay also exposed a display-dependent error: asking for one candidate removed the runner-up before the confidence check. The resolver now compares the two leading scores before limiting the displayed list.

When the query contains a romanised distinctive name followed by a Sinhala or Tamil primary or maha school type, normalisation retains the type. The intake caller prefers the extracted romanisation. If that field omits a type present only in the separate original-text field, the resolver cannot recover it from its input. Passing that additional field would require coordination with the intake extraction owner.

The offline regression suite checks spoken variants of all 543 MoE school names, a seeded spelling perturbation for each, and confirmation of the ambiguous voice query. Synthetic embedding tests exercise matching logic. They do not measure deployed voice accuracy.

For OCR, each page is processed separately. A fragment can join one horizontally separated neighbour with sufficient vertical overlap. Table cells and lines without boxes are excluded. The review added a regression where a margin marker overlaps a table cell but barely touches the next paragraph. Neither should be joined. Short adjacent prose on the same baseline can still look like a split row. Existing tests cover measured margin and year-column splits and clause segmentation against the English fixture. No new live OCR measurement was taken.
