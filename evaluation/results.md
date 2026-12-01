# Parser evaluation, 2026-12-01

100 hand-checked posts (89 listings, 11 not listings). Accuracy = share of fields exactly right, where "the post doesn't say" is also an answer. 'wrong values' counts values that are there but wrong (worse than missing: they spoil the statistics).

## regex

```
regex
field          correct  wrong  missing  accuracy
listing_type        78     22        0       78%
price               85      2        2       96%
rooms               79      5        5       89%
size_sqm            75     11        3       84%
floor               80      2        7       90%
city                78      8        3       88%
neighborhood        76      6        7       85%
street              58     18       13       65%
house_number        79      1        9       89%
entry_date          74      0       15       83%
broker              77      1       11       87%
features            55     30        4       62%
------------------------------------------------
overall            894    106       79       83%
```

