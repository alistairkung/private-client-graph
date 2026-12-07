"""Permanent exposure of the synthetic ARH development package in PR #347."""
from hashlib import sha256

# Include the two histories excluded from scored starter fixtures. Their original
# Sources and references were already exposed in the development package.
OPEN_CASE_IDS = frozenset((
    '1732f3d14e4dce42dc98bc6d6147104e',
    '37cff8cb7b08c00ccb46a4091b8cf4d2',
    '41b19bd95a4cf6ce436c16515ad2c819',
    '5b5ec21634d6ab24e313160acc343812',
    '66fae99e41590acc1375d3f5e3224405',
    'd4ca72de2043aaae0057fe5fc8f24f66',
))
OPEN_SOURCE_SHA256 = frozenset((
    '103362d596d968c7267f12c07b702dd9648b270e539ac1a06f9966aae46da70f',
    '18fcbfb8cd5e27fd92b5a34f99442fc16a2ea459af1cbeb16f910211809fa766',
    '27365e558c84c6d369a598e26f3ddf32273f407558323e4783541212c60ee47e',
    '4923296090b4ef35f15373c919dd77bcaed7b9b03c3bcf16a3ae146aab149fc9',
    '5229696e1f98f819c05c9420e676833f744fe37e77d3448afb63081b8413364a',
    '66e1a27b63e317e9b5a552221edcde81b2c8c91b6865a9154f8461506e1d49a2',
    '6e4e3928ecdc889d3c44a805cf311dec05e2a1ceac37a35b30fb998cd46d31bd',
    '6f2f12085e068634a7867fb2e937898cff9a688b1a2fbd67285f8e618b321f4b',
    '96e295febe9816072e6c4b027ed6d2acf2973fa8fc95fcee2044ba494342f6bf',
    '9e0f8473d120ff130ebe89a207ef570c402861275f2e65d7c1bdf2dce2000b57',
    'ac906afd31f29bf1990bb5274a7f79294fa9c435c6fa8cefc397a6b49977588d',
    'b6251ca269a0e8e9db9561903b9ae44586b4c198e679db43c6c9add938895791',
    'cf8269747601c96b9cd8831a89b0dc93ca2bc95e4c308dc3eb850f2151869456',
    'd159f6edae88271f1ad466866dcfe19652da12909f68995fa31395ede9167be6',
    'db8731e789ec8ddcd1de546fffceec438ba908b14d835ccac04d49841c96af2a',
    'dd997267ab3e1f2829624d432721171381ce2b66de96e8fe31ec6d311f10c4e7',
    'eb85d7402f9050bebce57551494f4454142dfb1ff5e067b1e2b84a614f438268',
    'fcaea8e06ba1f2464043eb0e50b337a123774269faa443545c1227cdf76c80a0',
))


def is_open_development(case_id: str, source_text: str) -> bool:
    return case_id in OPEN_CASE_IDS or sha256(source_text.encode()).hexdigest() in OPEN_SOURCE_SHA256
