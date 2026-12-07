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
    '01c0dbf3bcb1c3549b0f3ba054c642653d8a03896f2a757bf3bb1e69b0fe6131',
    '12e2b47ffc42a1f034bb5e5efb8ce05c2773991df52de1c5c7b3c910d4db0dc7',
    '1fc5692433e6cb5cb3666eb1b02dda4d81da490c8f906613611c45964a7401fa',
    '27c8fa2152d98f57fdcb1caab90cbf6d6016eef40877b37b1c3a3cc0978ed307',
    '3d42fd69d168435df5f857efda3de999332b528fa0a81cee5bbd0fd611f9aaa7',
    '5c2b764ecfbddbabf641fa365b385bdbfb04892b19b86a29bc500be2785b7177',
    '61c6e2ac2970a45b802f88608aa15b32ce822d050149615ccccc48d1f3448a00',
    '66e1a27b63e317e9b5a552221edcde81b2c8c91b6865a9154f8461506e1d49a2',
    '689dd2230cb1cbf92fff3ae154837a95b10f73f01587f6cbcd364260e036d32e',
    '6f2f12085e068634a7867fb2e937898cff9a688b1a2fbd67285f8e618b321f4b',
    '7559e14b985ec50eeef03c5b6c87ada9545b8d091c4fa80d29ef871e0b405741',
    '7eea15fa35c6483838da64490da97044bdf2af29b4ba99761729dbd26ce56529',
    '96e295febe9816072e6c4b027ed6d2acf2973fa8fc95fcee2044ba494342f6bf',
    '9e0f8473d120ff130ebe89a207ef570c402861275f2e65d7c1bdf2dce2000b57',
    'b117a3a439b5bb54638ea6ee1b057f1378f61ad2fd7a6f1cdde685e83ea205f1',
    'bf6abe9da2c42278fba2c9e1a999c24471985ac874a4294fb7deda0938a0ea96',
    'db8731e789ec8ddcd1de546fffceec438ba908b14d835ccac04d49841c96af2a',
    'eb85d7402f9050bebce57551494f4454142dfb1ff5e067b1e2b84a614f438268',
))


def is_open_development(case_id: str, source_text: str) -> bool:
    return case_id in OPEN_CASE_IDS or sha256(' '.join(source_text.split()).encode()).hexdigest() in OPEN_SOURCE_SHA256
