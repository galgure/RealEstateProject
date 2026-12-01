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

## opus-5-5

```
opus-5-5
field          correct  wrong  missing  accuracy
listing_type        96      4        0       96%
price               87      0        2       98%
rooms               86      0        3       97%
size_sqm            87      0        2       98%
floor               87      0        2       98%
city                84      1        4       94%
neighborhood        83      5        1       93%
street              83      1        5       93%
house_number        87      0        2       98%
entry_date          86      1        2       97%
broker              87      0        2       98%
features            75     10        4       84%
------------------------------------------------
overall           1028     22       29       95%
```

## haiku-5-5

```
haiku-5-5
field          correct  wrong  missing  accuracy
listing_type        95      5        0       95%
price               87      0        2       98%
rooms               84      2        3       94%
size_sqm            87      0        2       98%
floor               84      2        3       94%
city                77     10        2       87%
neighborhood        79      8        2       89%
street              82      2        5       92%
house_number        87      0        2       98%
entry_date          86      1        2       97%
broker              87      0        2       98%
features            69     16        4       78%
------------------------------------------------
overall           1004     46       29       93%
```

## Side by side

```
field              regex  opus-5-5 haiku-5-5
listing_type         78%       96%       95%
price                96%       98%       98%
rooms                89%       97%       94%
size_sqm             84%       98%       98%
floor                90%       98%       94%
city                 88%       94%       87%
neighborhood         85%       93%       89%
street               65%       93%       92%
house_number         89%       98%       98%
entry_date           83%       97%       97%
broker               87%       98%       98%
features             62%       84%       78%
--------------------------------------------
overall              83%       95%       93%
wrong values         106        22        46
```

- AI parser (claude-opus-5-5, prompt v1): 93 paid calls, 0 failed, 347,518 input tokens (287,385 from the prompt cache), 9,701 output tokens, about $0.49
- AI parser (claude-haiku-5-5, prompt v1): 93 paid calls, 0 failed, 347,518 input tokens (287,385 from the prompt cache), 22,917 output tokens, about $0.02

## Where opus-5-5 did worse than regex (16)

- post 2220414865188703 city: expected תל אביב, got None
- post 2214801502416706 features: expected ['parking'], got ['balcony', 'furnished', 'parking']
- post 4874447266175456 neighborhood: expected None, got יפו
- post 4874447266175456 features: expected [], got ['furnished']
- post 3732089636953809 neighborhood: expected None, got דרום העיר
- post 4838143303139186 entry_date: expected None, got 11
- post 29780129198286436 features: expected [], got ['furnished']
- post 2232165150680341 features: expected ['balcony', 'parking', 'pets_allowed', 'safe_room'], got ['balcony', 'parking', 'safe_room']
- post 2217642398799283 features: expected ['balcony'], got []
- post 4821041271516056 city: expected תל אביב, got None
- post 29748080441491312 features: expected ['air_conditioning', 'elevator'], got ['air_conditioning', 'elevator', 'furnished']
- post 4850528618567321 neighborhood: expected None, got לב יפו
- post 3706261592869947 street: expected אבן גבירול, got None
- post 3713566432139463 features: expected ['safe_room'], got ['furnished', 'safe_room']
- post 4825267744426742 street: expected פומפדיתא, got פומבדיתא
- post 4823736831246500 neighborhood: expected רמת אביב, got None

## Where haiku-5-5 did worse than regex (32)

- post 4862633834023466 city: expected None, got תל אביב
- post 4862633834023466 neighborhood: expected None, got יהודה המכבי
- post 2214801502416706 features: expected ['parking'], got ['furnished', 'parking']
- post 2227444167819106 features: expected ['balcony', 'parking', 'safe_room'], got ['parking', 'safe_room']
- post 2226544184575771 floor: expected None, got 0
- post 4874447266175456 rooms: expected None, got 1.0
- post 4874447266175456 neighborhood: expected None, got יפו
- post 4874447266175456 features: expected [], got ['furnished']
- post 2206720279891495 neighborhood: expected לב העיר, got None
- post 2239514649945391 features: expected ['furnished', 'pets_allowed'], got ['furnished', 'pets_allowed', 'safe_room']
- post 3134374613429538 features: expected ['balcony', 'parking', 'pets_allowed'], got ['balcony', 'furnished', 'parking', 'safe_room']
- post 3732089636953809 neighborhood: expected None, got דרום העיר
- post 4829821777304672 rooms: expected None, got 1.0
- post 4838143303139186 entry_date: expected None, got 11
- post 29780129198286436 features: expected [], got ['furnished']
- post 3595113140651460 city: expected None, got תל אביב
- post 3595113140651460 neighborhood: expected None, got מיטאון
- post 2232165150680341 floor: expected None, got 2
- post 2232165150680341 features: expected ['balcony', 'parking', 'pets_allowed', 'safe_room'], got ['parking', 'pets_allowed', 'safe_room']
- post 4849251725361677 features: expected ['balcony', 'parking'], got ['parking']
- post 2217642398799283 features: expected ['balcony'], got []
- post 4821041271516056 features: expected ['balcony', 'furnished'], got ['furnished']
- post 29748080441491312 city: expected None, got תל אביב
- post 29748080441491312 features: expected ['air_conditioning', 'elevator'], got ['air_conditioning', 'elevator', 'furnished']
- post 4841198612833655 city: expected None, got תל אביב
- post 3713566432139463 features: expected ['safe_room'], got ['furnished', 'safe_room']
- post 2210046539558869 city: expected None, got תל אביב
- post 2228605094369680 city: expected None, got תל אביב
- post 2225514064678783 city: expected None, got תל אביב
- post 4825267744426742 street: expected פומפדיתא, got פומבדיתא
- post 2243770579519798 city: expected None, got תל אביב
- post 4820095208277329 city: expected None, got תל אביב

