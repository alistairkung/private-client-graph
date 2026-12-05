"""Draw editable poster SVGs with optional 3× PNG and WebP exports."""

import argparse
from io import BytesIO
import json
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
SVG = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG)

FONT = 'Arial, Liberation Sans, sans-serif'
INK = '#182638'
MUTED = '#465b70'
RULE = '#c7d3df'
BLUE = '#295b98'
BLUE_LIGHT = '#eff5fc'
VIOLET = '#5f4788'
VIOLET_LIGHT = '#f4f0f9'
TEAL = '#0c5f59'
TEAL_LIGHT = '#edf7f3'
SLATE_LIGHT = '#f4f6f9'
WHITE = '#ffffff'


def element(parent, tag, **attributes):
    return ET.SubElement(parent, f'{{{SVG}}}{tag}', {
        key.replace('_', '-'): str(value) for key, value in attributes.items()
    })


def label(parent, x, y, value, *, size=22, weight=400, color=INK, anchor='start'):
    element(parent, 'text', x=x, y=y, font_family=FONT, font_size=size,
            font_weight=weight, fill=color, text_anchor=anchor).text = str(value)


def panel(parent, x, y, width, height, *, fill=WHITE, border=None, radius=14):
    stroke = {'stroke': border, 'stroke_width': 1.5} if border else {}
    element(parent, 'rect', x=x, y=y, width=width, height=height, rx=radius, fill=fill, **stroke)


def line(parent, d, *, tone='flow', arrow=False):
    colors = {'flow': MUTED, 'benchmark': BLUE, 'architecture': VIOLET, 'evidence': TEAL}
    marker = {'marker_end': f'url(#{tone}-arrow)'} if arrow else {}
    element(parent, 'path', d=d, fill='none', stroke=colors[tone], stroke_width=2.5,
            stroke_linecap='round', stroke_linejoin='round', **marker)


def figure(bottom, title, description, *, top, width=1200, background=WHITE):
    height = bottom - top
    root = ET.Element(f'{{{SVG}}}svg', {
        'viewBox': f'0 {top} {width} {height}', 'width': str(width), 'height': str(height),
        'role': 'img', 'aria-labelledby': 'figure-title figure-description',
    })
    element(root, 'title', id='figure-title').text = title
    element(root, 'desc', id='figure-description').text = description
    if background is not None:
        element(root, 'rect', y=top, width=width, height=height, fill=background)
    defs = element(root, 'defs')
    for name, color in [('flow', MUTED), ('benchmark', BLUE), ('architecture', VIOLET), ('evidence', TEAL)]:
        marker = element(defs, 'marker', id=f'{name}-arrow', viewBox='0 0 10 10',
                         markerWidth=6, markerHeight=6, refX=9, refY=5, orient='auto')
        element(marker, 'path', d='M0 0 L10 5 L0 10 Z', fill=color)
    return root


def methodology():
    root = figure(535, 'How we improve evidence-grounded graphs',
                  'Human-directed eval-driven development. Researchers define success, qualify and freeze '
                  'the benchmark, and run a baseline before '
                  'changing the architecture. They compare the candidate with its control on the same benchmark '
                  'and reflect on the result. They turn adversarial hypotheses into targeted evaluations for later benchmark versions.',
                  top=136)

    sequence = element(root, 'g', id='evaluation-driven-sequence')
    methodology_step(sequence, 48, 'Define success', [
        'Accurate relationships', 'Sufficient documentary proof',
    ], fill=BLUE_LIGHT, tone=BLUE)
    methodology_step(sequence, 329, 'Build the evaluation', [
        'Independently qualify Cases', 'Freeze the benchmark', 'Run the baseline',
    ], fill=BLUE_LIGHT, tone=BLUE)
    methodology_step(sequence, 610, 'Change architecture', [
        'Plan and implement', 'one candidate',
    ], fill=VIOLET_LIGHT, tone=VIOLET)
    methodology_step(sequence, 891, 'Compare with control', [
        'Graph and Evidence quality', 'Cost and latency',
    ], fill=TEAL, tone=WHITE)
    for left in (309, 590, 871):
        line(sequence, f'M{left} 221 H{left + 20}', arrow=True)

    adversarial_testing = element(root, 'g', id='adversarial-testing')
    element(adversarial_testing, 'rect', x=423, y=335, width=552, height=110, rx=15,
            fill='none', stroke=BLUE, stroke_width=2.5, stroke_dasharray='1 6', stroke_linecap='round')
    panel(adversarial_testing, 492, 320, 192, 29, radius=0)
    label(adversarial_testing, 504, 342, 'Adversarial testing', size=20, weight=700, color=BLUE)

    targeted_evals = element(adversarial_testing, 'g', id='targeted-evals')
    panel(targeted_evals, 442, 354, 182, 74, fill=BLUE_LIGHT)
    label(targeted_evals, 533, 386, 'Build targeted evals', size=18, weight=700, color=BLUE, anchor='middle')
    label(targeted_evals, 533, 410, 'For a later version', size=17, color=MUTED, anchor='middle')

    reflection = element(adversarial_testing, 'g', id='reflection')
    panel(reflection, 645, 354, 310, 74, fill=TEAL_LIGHT, border=TEAL)
    label(reflection, 800, 385, 'Reflection', size=29, weight=700, color=TEAL, anchor='middle')
    label(reflection, 800, 411, 'Form adversarial hypotheses', size=21, color=MUTED, anchor='middle')
    line(adversarial_testing, 'M645 391 H624', tone='benchmark', arrow=True)

    feedback = element(root, 'g', id='comparison-feedback')
    line(feedback, 'M1022 283 V372 Q1022 391 1003 391 H955', tone='evidence', arrow=True)
    line(feedback, 'M742 354 V283', tone='architecture', arrow=True)
    line(feedback, 'M475 354 V283', tone='benchmark', arrow=True)
    label(feedback, 765, 321, 'Next intervention', size=19, weight=700, color=VIOLET)

    label(root, 600, 479, 'Evaluator–optimizer at research scale',
          size=25, weight=700, color=TEAL, anchor='middle')
    label(root, 600, 510, 'Each matched comparison uses the same frozen benchmark.',
          size=22, color=MUTED, anchor='middle')
    return root


def methodology_step(parent, x, title, details, *, fill, tone):
    panel(parent, x, 152, 261, 131, fill=fill)
    label(parent, x + 16, 186, title, size=23, weight=700, color=tone)
    color = WHITE if tone == WHITE else MUTED
    for index, detail in enumerate(details):
        label(parent, x + 16, 220 + index * 25, detail, size=18, color=color)


def autonomous_architecture_research():
    root = figure(
        594, 'Autonomous architecture research',
        'The owner configures the research grant, access policy and scientific objective. Trusted infrastructure '
        'enforces these commitments across the workflow. '
        'In the Improver harness, the trusted research team interprets results and the Coordinator commits an intervention. '
        'OpenCode edits a candidate checkout inside Development Docker. Incumbent and admitted candidate '
        'execute in separate Docker environments. '
        'The Evaluation harness groups protected execution with Canonical Evaluation, which scores the two outputs '
        'outside the containers against the same frozen benchmark. '
        'Experimental feedback returns to the Research Analyst.',
        top=93, width=1060,
    )

    rsi_research_mandate(root)
    loop = element(root, 'g', id='rsi-main-loop', transform='translate(0 76)')

    improver = rsi_harness(loop, 'improver-harness', 34, 322, 291, 'Improver harness', BLUE)
    research = element(improver, 'g', id='trusted-research-team')
    label(research, 195, 150, 'Trusted research team', size=22, weight=700, color=BLUE, anchor='middle')
    panel(research, 46, 160, 298, 236, fill=BLUE_LIGHT, border=BLUE)
    rsi_step(research, 61, 176, 268, 'Research Analyst', 'Interpret results',
             fill=WHITE, title_color=BLUE)
    rsi_step(research, 61, 250, 268, 'Intervention Designer', 'Propose experiments',
             fill=WHITE, title_color=BLUE)
    rsi_step(research, 61, 324, 268, 'Coordinator', 'Select and commit',
             fill=BLUE, title_color=WHITE, detail_color=WHITE)
    line(research, 'M195 232 V250', tone='benchmark', arrow=True)
    line(research, 'M195 306 V324', tone='benchmark', arrow=True)

    development = element(loop, 'g', id='development-docker')
    label(development, 503, 150, 'Development Docker', size=22, weight=700, color=VIOLET, anchor='middle')
    docker_boundary(development, 390, 160, 226, 236, fill=VIOLET_LIGHT, tone=VIOLET)
    rsi_step(development, 405, 211, 196, 'OpenCode agent', 'Implement change',
             fill=WHITE, title_color=VIOLET)
    rsi_step(development, 405, 324, 196, 'Candidate checkout', 'Editable code',
             fill=WHITE, title_color=VIOLET, title_size=18.5)
    line(development, 'M503 267 V324', tone='architecture', arrow=True)

    evaluator = rsi_harness(loop, 'evaluation-harness', 700, 326, 266, 'Evaluation harness', TEAL)
    protected = element(evaluator, 'g', id='protected-execution')
    for x, name, identity in ((726, 'Incumbent', 'incumbent-docker'), (869, 'Candidate', 'candidate-docker')):
        container = element(protected, 'g', id=identity)
        docker_boundary(container, x, 174, 131, 61, fill=WHITE, tone=TEAL)
        label(container, x + 65.5, 200, name, size=20, weight=700, color=TEAL, anchor='middle')
        label(container, x + 65.5, 223, 'Docker', size=17, color=MUTED, anchor='middle')

    evaluation = element(evaluator, 'g', id='canonical-evaluation')
    panel(evaluation, 713, 284, 300, 84, fill=TEAL, radius=12)
    label(evaluation, 863, 311, 'Canonical Evaluation', size=24, weight=700, color=WHITE, anchor='middle')
    label(evaluation, 863, 337, 'Graph and Evidence quality', size=18, color=WHITE, anchor='middle')
    label(evaluation, 863, 358, 'Same frozen benchmark', size=16, color=WHITE, anchor='middle')

    handoffs = element(loop, 'g', id='intervention-and-execution-handoffs')
    line(handoffs, 'M329 352 H367 V239 H405', tone='architecture', arrow=True)
    line(handoffs, 'M601 352 H692 V155 H935 V174', tone='evidence', arrow=True)
    line(handoffs, 'M792 235 V257 H935 V235', tone='evidence')
    line(handoffs, 'M863 257 V284', tone='evidence', arrow=True)

    feedback = element(loop, 'g', id='experimental-feedback')
    line(feedback, 'M863 368 V433 H25 V204 H61', tone='evidence', arrow=True)
    panel(feedback, 376, 418, 308, 30, fill=TEAL, radius=8)
    label(feedback, 530, 439, 'Experimental feedback', size=19, weight=700, color=WHITE, anchor='middle')

    panel(loop, 46, 467, 968, 37, fill=SLATE_LIGHT, radius=8)
    label(loop, 530, 492, 'Progress-aware execution · Bounded recovery · Trusted validation',
          size=18, color=MUTED, anchor='middle')
    return root


def rsi_research_mandate(parent):
    strip = element(parent, 'g', id='owner-configured-research-mandate')
    panel(strip, 46, 109, 968, 63, fill=SLATE_LIGHT, border=RULE, radius=8)
    label(strip, 60, 129, 'Owner-configured', size=16.5, weight=700)
    label(strip, 60, 147, 'research mandate', size=16.5, weight=700)
    label(strip, 60, 164, 'Trusted enforcement', size=14, color=MUTED)
    for divider in (207, 448, 710):
        element(strip, 'line', x1=divider, y1=119, x2=divider, y2=162, stroke=RULE, stroke_width=1)
    for x, title, first, second in (
        (223, 'Research grant', 'Budget · Time allowance', 'Experiment limits'),
        (464, 'Access policy', 'Whitelisted files · Permitted tools', 'Information isolation'),
        (727, 'Scientific objective', 'Quality metrics · Regression guardrails', 'Promotion criteria'),
    ):
        label(strip, x, 130, title, size=18, weight=700)
        label(strip, x, 148, first, size=16, color=MUTED)
        label(strip, x, 165, second, size=16, color=MUTED)

    wiring = element(strip, 'g', id='mandate-constrains-harnesses')
    element(wiring, 'path', d='M529 172 V181 M63 181 H727',
            fill='none', stroke=MUTED, stroke_width=1.4, stroke_dasharray='3 4')
    for x in (63, 727):
        element(wiring, 'path', d=f'M{x} 181 V195', fill='none', stroke=MUTED, stroke_width=1.4,
                stroke_dasharray='3 4', marker_end='url(#flow-arrow)')


def rsi_harness(parent, identity, x, width, height, title, tone):
    group = element(parent, 'g', id=identity)
    center = x + width / 2
    element(group, 'rect', x=x, y=119, width=width, height=height, rx=15, fill='none',
            stroke=tone, stroke_width=2.3, stroke_dasharray='1 6', stroke_linecap='round')
    panel(group, center - 95, 106, 190, 22, radius=0)
    label(group, center, 124, title, size=18, weight=700, color=tone, anchor='middle')
    return group


def rsi_step(parent, x, y, width, title, detail, *, fill, title_color, detail_color=MUTED,
             title_size=21):
    panel(parent, x, y, width, 56, fill=fill, radius=8)
    center = x + width / 2
    label(parent, center, y + 24, title, size=title_size, weight=700, color=title_color, anchor='middle')
    label(parent, center, y + 46, detail, size=16.5, color=detail_color, anchor='middle')


def docker_boundary(parent, x, y, width, height, *, fill, tone):
    element(parent, 'rect', x=x, y=y, width=width, height=height, rx=12, fill=fill,
            stroke=tone, stroke_width=1.5, stroke_dasharray='5 4')


def autonomous_benchmark_authoring():
    root = figure(
        392, 'Goal-Driven Autonomous Benchmark Authoring',
        'The owner sets coverage objectives, resource constraints and scientific criteria. Within the Authoring '
        'harness, the study Coordinator monitors coverage and plans Case commissions. Multi-agent Case generation '
        'includes independent scientific qualification. Only independently admitted Cases enter the benchmark '
        'portfolio. Qualification outcomes and remaining coverage gaps feed back into goal monitoring. '
        'The companion inset details the authoring and qualification subprocess.',
        top=0, width=1060,
    )

    mandate = element(root, 'g', id='owner-configured-benchmark-mandate')
    panel(mandate, 34, 16, 990, 71, fill=SLATE_LIGHT, border=RULE, radius=10)
    for x, title, detail in (
        (186, 'Goal Setting', 'Coverage objectives'),
        (529, 'Resource constraints', 'Budget and time'),
        (872, 'Guardrails', 'Scientific criteria'),
    ):
        label(mandate, x, 44, title, size=22, weight=700, anchor='middle')
        label(mandate, x, 69, detail, size=17, color=MUTED, anchor='middle')
    element(mandate, 'path', d='M186 87 V112', fill='none', stroke=MUTED, stroke_width=1.5,
            stroke_dasharray='4 4')

    harness = element(root, 'g', id='authoring-harness')
    element(harness, 'rect', x=34, y=112, width=304, height=180, rx=12, fill=BLUE_LIGHT,
            stroke=BLUE, stroke_width=1.8, stroke_dasharray='4 4')
    label(harness, 186, 142, 'Authoring harness', size=22, weight=700, color=BLUE, anchor='middle')
    rsi_step(harness, 53, 158, 266, 'Goal Monitoring', 'Identify coverage gaps',
             fill=WHITE, title_color=BLUE)
    rsi_step(harness, 53, 222, 266, 'Planning', 'Commission Cases',
             fill=BLUE, title_color=WHITE, detail_color=WHITE)

    generation = element(root, 'g', id='case-generation-and-qualification')
    panel(generation, 398, 150, 304, 122, fill=VIOLET_LIGHT, border=VIOLET, radius=12)
    label(generation, 550, 183, 'Multi-agent Case', size=23, weight=700, color=VIOLET, anchor='middle')
    label(generation, 550, 209, 'generation', size=23, weight=700, color=VIOLET, anchor='middle')
    label(generation, 550, 241, 'Independent qualification', size=18, color=VIOLET, anchor='middle')

    accepted = element(root, 'g', id='qualified-cases')
    panel(accepted, 758, 150, 266, 122, fill=TEAL_LIGHT, border=TEAL, radius=12)
    label(accepted, 891, 184, 'Qualified Cases', size=23, weight=700, color=TEAL, anchor='middle')
    label(accepted, 891, 216, 'Benchmark portfolio', size=18, color=TEAL, anchor='middle')
    label(accepted, 891, 241, 'Admitted Cases only', size=16, color=TEAL, anchor='middle')
    line(root, 'M319 250 H398', arrow=True)
    line(root, 'M702 211 H758', arrow=True)

    feedback = element(root, 'g', id='qualification-and-goal-feedback')
    line(feedback, 'M891 272 V351 H29 V186 H53', tone='evidence', arrow=True)
    line(feedback, 'M550 272 V351', tone='evidence')
    panel(feedback, 274, 322, 510, 55, fill=TEAL, radius=8)
    label(feedback, 529, 345, 'Evaluation and Monitoring', size=21, weight=700, color=WHITE, anchor='middle')
    label(feedback, 529, 365, 'Qualification outcomes · Remaining coverage gaps',
          size=16.5, color=WHITE, anchor='middle')
    return root


def integrated_future_state():
    root = figure(
        350, 'Proposed integrated future state',
        'A human-defined mandate governs Autonomous Benchmark Authoring and Recursive Self-Improvement. '
        'Authoring contributes independently qualified Cases between rounds and receives coverage gaps. '
        'Recursive Self-Improvement submits candidate architectures and receives experimental feedback. '
        'Protected Canonical Evaluation compares the incumbent and candidate on the same frozen benchmark snapshot. '
        'Independent human approval of improvements follows evaluation and determines what becomes the next incumbent. '
        'This integrated workflow is proposed.',
        top=0, width=1200,
    )

    mandate = element(root, 'g', id='shared-human-mandate')
    panel(mandate, 24, 14, 1152, 48, fill=SLATE_LIGHT, border=RULE, radius=9)
    label(mandate, 600, 46, 'Human-defined Goal Setting · Resource Constraints · Guardrails',
          size=22, weight=700, anchor='middle')
    element(mandate, 'path', d='M180 62 V96 M1020 62 V96', fill='none', stroke=MUTED,
            stroke_width=1.7, stroke_dasharray='5 4')

    for x, identity, first, second, tone, fill in (
        (35, 'autonomous-benchmark-authoring', 'Autonomous', 'Benchmark Authoring', BLUE, BLUE_LIGHT),
        (875, 'recursive-self-improvement', 'Recursive', 'Self-Improvement (RSI)', VIOLET, VIOLET_LIGHT),
    ):
        system = element(root, 'g', id=identity)
        center = x + 145
        panel(system, x, 96, 290, 112, fill=fill, border=tone, radius=11)
        label(system, center, 129, first, size=23, weight=700, color=tone, anchor='middle')
        label(system, center, 155, second, size=23, weight=700, color=tone, anchor='middle')
        label(system, center, 186, 'Monitoring · Planning', size=18, color=tone, anchor='middle')

    evaluation = element(root, 'g', id='protected-canonical-evaluation')
    panel(evaluation, 455, 96, 290, 112, fill=TEAL, radius=11)
    label(evaluation, 600, 125, 'Protected Canonical', size=23, weight=700, color=WHITE, anchor='middle')
    label(evaluation, 600, 150, 'Evaluation', size=23, weight=700, color=WHITE, anchor='middle')
    label(evaluation, 600, 176, 'Quality · Cost · Latency', size=18, color=WHITE, anchor='middle')
    label(evaluation, 600, 197, 'Frozen benchmark snapshots', size=16, color=WHITE, anchor='middle')

    handoffs = element(root, 'g', id='evaluation-inputs')
    line(handoffs, 'M325 162 H455', tone='benchmark', arrow=True)
    line(handoffs, 'M875 162 H745', tone='architecture', arrow=True)
    for x, first, second, tone in (
        (390, 'Qualified', 'benchmark Cases', BLUE),
        (810, 'Candidate', 'architectures', VIOLET),
    ):
        label(handoffs, x, 126, first, size=13.5, weight=700, color=tone, anchor='middle')
        label(handoffs, x, 143, second, size=13.5, weight=700, color=tone, anchor='middle')

    feedback = element(root, 'g', id='evaluation-feedback')
    line(feedback, 'M484 208 V263 H180 V208', tone='benchmark', arrow=True)
    line(feedback, 'M716 208 V263 H1020 V208', tone='architecture', arrow=True)
    label(feedback, 332, 250, 'Coverage gaps', size=18, weight=700, color=BLUE, anchor='middle')
    label(feedback, 868, 250, 'Experimental feedback', size=18, weight=700, color=VIOLET, anchor='middle')

    promotion = element(root, 'g', id='independent-human-approval')
    line(promotion, 'M600 208 V282', tone='evidence', arrow=True)
    panel(promotion, 383, 282, 434, 54, fill=TEAL_LIGHT, border=TEAL, radius=9)
    label(promotion, 600, 305, 'Independently approved PCG improvements',
          size=19, weight=700, color=TEAL, anchor='middle')
    label(promotion, 600, 324, 'Human approval required', size=14, color=TEAL, anchor='middle')
    return root


def evidence_example(reference):
    proof = reference['proof']
    qualified = reference['qualified']
    first, _, second = proof['edge']
    statement, attendance = proof['members']
    root = figure(716, 'A correct relationship can still lack proof',
                  f"Benchmark v4, Condition {proof['condition']}. A family statement and an attendance record "
                  'jointly establish a named parentage relationship. Three illustrative evidence outcomes '
                  'share a correct graph edge.', top=110)

    join = element(root, 'g', id='join-on-conversation-reference')
    line(join, 'M150 270 V289 Q150 302 163 302 H600 V330', tone='evidence', arrow=True)
    line(join, 'M1050 270 V289 Q1050 302 1037 302 H600', tone='evidence')

    documents = element(root, 'g', id='document-excerpts')
    proof_document(documents, 48, 'A', 'Relayed family statement',
                   excerpt(statement, 'Conversation reference:'), excerpt(statement, first))
    proof_document(documents, 620, 'B', 'Attendance record',
                   excerpt(attendance, 'Reference:'), excerpt(attendance, 'Current full name:'))
    panel(join, 417, 286, 366, 29, fill=WHITE, radius=0)
    label(join, 600, 308, 'Same conversation reference', size=20,
          weight=700, color=TEAL, anchor='middle')

    relationship = element(root, 'g', id='supported-edge')
    panel(relationship, 255, 331, 690, 81, fill=TEAL)
    label(relationship, 600, 360, 'Jointly supported by A and B', size=20, color=WHITE, anchor='middle')
    label(relationship, 600, 391, f'{first} is {second}’s parent',
          size=25, weight=700, color=WHITE, anchor='middle')

    outcomes = element(root, 'g', id='illustrative-evidence-outcomes')
    label(outcomes, 48, 460, 'Illustrative outcomes with the same correct edge', size=23, weight=700)
    evidence_outcome(outcomes, 48, 'No Evidence', ())
    evidence_outcome(outcomes, 425, 'Partial Evidence', ('A',))
    evidence_outcome(outcomes, 802, 'Complete Evidence', ('A', 'B'))

    score = element(root, 'g', id='evidence-adjusted-f1')
    element(score, 'line', x1=48, y1=583, x2=1152, y2=583, stroke=RULE, stroke_width=1.5)
    label(score, 48, 635, 'Evidence-Adjusted F1 =', size=29, weight=700)
    label(score, 528, 615, '2TP', size=25, anchor='middle')
    element(score, 'line', x1=400, y1=627, x2=656, y2=627, stroke=INK, stroke_width=1.5)
    label(score, 528, 652, '2TP + FP + FN + αU', size=24, anchor='middle')
    label(score, 724, 636, f"α = {qualified['formal_targets']} / {qualified['expected_relationships']}",
          size=25, weight=700)
    label(score, 48, 690, 'U counts recovered formal targets without complete proof. Each adds α to the denominator.',
          size=21, color=MUTED)
    return root


def excerpt(member, prefix):
    """Select a whole line of the verified member and preserve its wording."""
    return next(row.strip() for row in member['quotation'].splitlines()
                if row.startswith(prefix))


def proof_document(parent, x, letter, name, reference, quotation):
    group = element(parent, 'g', id=f'document-{letter.lower()}')
    panel(group, x, 126, 532, 145, fill=BLUE_LIGHT)
    icon(group, x + 21, 145, 'document', BLUE)
    label(group, x + 57, 169, f'Document {letter} · {name}', size=24, weight=700, color=BLUE)
    label(group, x + 23, 211, f'“{reference}”', size=23, weight=700, color=BLUE)
    label(group, x + 23, 245, f'“{quotation}”', size=24)


def evidence_outcome(parent, x, title, attached):
    complete = len(attached) == 2
    panel(parent, x, 475, 350, 83, fill=TEAL_LIGHT if complete else SLATE_LIGHT)
    label(parent, x + 18, 525, title, size=24, weight=700, color=TEAL if complete else INK)
    for i, letter in enumerate(('A', 'B')):
        included = letter in attached
        center = x + 286 + i * 40
        element(parent, 'circle', cx=center, cy=516, r=16,
                fill=TEAL if included else WHITE, stroke=TEAL if included else RULE, stroke_width=1.5)
        label(parent, center, 522, letter if included else '–', size=19, weight=700,
              color=WHITE if included else MUTED, anchor='middle')


def population(reference):
    q = reference['qualified']
    u8 = reference['u8']
    root = figure(361, 'Benchmark v4 population',
                  'Nineteen independent histories yield 34 qualified Conditions and 113 expected relationship '
                  'instances. Of these, 71 have formal proof targets and 30 require multiple Sources. '
                  'U8 is reported separately and excluded from formal proof metrics.', top=76)

    cohort = element(root, 'g', id='qualified-development-population')
    stat(cohort, 48, 158, q['histories'], ('Independent', 'documentary histories'))
    stat(cohort, 290, 158, q['conditions'], ('Qualified', 'Conditions'))
    stat(cohort, 477, 158, q['expected_relationships'], ('Expected relationship', 'instances'))
    line(cohort, 'M206 139 H269', tone='benchmark', arrow=True)
    line(cohort, 'M382 139 H455', tone='benchmark', arrow=True)
    line(cohort, 'M605 139 H708', tone='evidence', arrow=True)
    panel(cohort, 708, 92, 444, 157, fill=TEAL_LIGHT)
    stat(cohort, 728, 153, q['formal_targets'], ('Formal proof', 'targets'), tone=TEAL, size=51)
    line(cohort, 'M824 138 H898', tone='evidence', arrow=True)
    stat(cohort, 918, 153, q['multi_source_targets'], ('Multi-Source', 'proof targets'), tone=TEAL, size=51)

    challenge = element(root, 'g', id='u8-challenge')
    panel(challenge, 48, 267, 1104, 46, fill=SLATE_LIGHT, radius=8)
    label(challenge, 66, 297, f"U8 challenge · {u8['sources']} Sources", size=24, weight=700)
    label(challenge, 1133, 297, 'Outside formal proof metrics', size=22, color=MUTED, anchor='end')
    label(root, 48, 344, 'Matched architecture comparisons reuse the same qualified population.',
          size=22, color=MUTED)
    return root


def stat(parent, x, y, value, lines, *, tone=BLUE, size=58):
    label(parent, x, y, value, size=size, weight=700, color=tone)
    for i, text in enumerate(lines):
        label(parent, x, y + 31 + i * 25, text, size=21, weight=700)


CASE_CENTER = 167
CASE_AGENTS = {
    'designer': ('Matter Designer', ('Plans the documentary history', 'and Source briefs.'),
                 'M9 2 H15 V8 H9 Z M2 16 H8 V22 H2 Z M16 16 H22 V22 H16 Z M12 8 V12 M5 16 V12 H19 V16'),
    'authors': ('Source Authors', ('Write participant-specific', 'documents.'),
                'M5 2 H15 L20 7 V22 H5 Z M15 2 V7 H20 M8 12 H17 M8 16 H17'),
    'realism': ('Realism Reviewer', ('Checks plausibility before', 'the Source freeze.'),
                'M2 12 Q12 1 22 12 Q12 23 2 12 Z M15 12 A3 3 0 1 1 9 12 A3 3 0 1 1 15 12'),
    'reviewers': ('Blind Reviewers', ('Read the same Sources with', 'the intended answers withheld.'),
                  'M16 7 A4 4 0 1 1 8 7 A4 4 0 1 1 16 7 M4 22 V20 A8 8 0 0 1 20 20 V22'),
    'adjudicator': ('Adjudicator', ('Reconciles both readings', 'against the Sources.'),
                    'M12 3 V21 M7 21 H17 M4 7 H20 M6 7 L2 15 H10 Z M18 7 L14 15 H22 Z'),
    'audit': ('Adversarial Auditor', ('Checks proof routes and', 'documentary controls.'),
              'M12 2 L21 6 V12 Q21 18 12 22 Q3 18 3 12 V6 Z M8 12 L11 15 L16 9'),
    'evidence': ('Evidence Adjudicator', ('Verifies documentary support', 'and approves proof routes.'),
                 'M12 3 V21 M7 21 H17 M4 7 H20 M6 7 L2 15 H10 Z M18 7 L14 15 H22 Z'),
}


def qualification():
    root = figure(798, 'Independent qualification',
                  'The v3 method inherited by v4. Square agent icons show the flow for one Condition. '
                  'Their roles are explained in the key. Two blind readers work independently before '
                  'one Adjudicator, an Adversarial Auditor and human owner admission.',
                  top=110, width=640)

    flow = element(root, 'g', id='per-condition-handoffs')
    for start, end in ((189, 208), (266, 285), (343, 363),
                       (569, 588), (646, 666), (702, 725)):
        line(flow, f'M{CASE_CENTER} {start} V{end}', arrow=True)
    construction = element(root, 'g', id='historical-construction')
    agent_square(construction, CASE_CENTER, 131, 'designer')
    agent_square(construction, CASE_CENTER, 208, 'authors')
    agent_square(construction, CASE_CENTER, 285, 'realism')
    case_gate(construction, 363, 36, 'Locked Sources', fill=BLUE_LIGHT, tone=BLUE)

    review = element(root, 'g', id='two-blind-readers')
    reviewer_fork(review, 399, 429, 511, (107, 227), 50)

    adjudication = element(root, 'g', id='historical-reconciliation')
    agent_square(adjudication, CASE_CENTER, 511, 'adjudicator')
    agent_square(adjudication, CASE_CENTER, 588, 'audit')
    case_gate(adjudication, 666, 36, 'Owner admission')
    case_gate(adjudication, 725, 42, 'Qualified reference', fill=TEAL_LIGHT, tone=TEAL)

    agent_key(root, 769, ('designer', 'authors', 'realism', 'reviewers', 'adjudicator', 'audit'), [
        'Two blind readings per Condition.',
        'The owner admits the audited key.',
    ])
    return root


def multi_agent_case_generation():
    root = figure(637, 'Multi-agent Case generation',
                  'The Benchmark v5 five-seat development profile. Square agent icons show the roles '
                  'explained in the key. A vote filters the five blind reviewers’ propositions before '
                  'an independent Evidence Adjudicator verifies support and proof routes for the qualified ground truth.',
                  top=115, width=334, background=None)

    flow = element(root, 'g', id='v5-case-handoffs')
    for start, end in ((189, 207), (265, 283), (475, 493), (551, 569)):
        line(flow, f'M{CASE_CENTER} {start} V{end}', arrow=True)

    construction = element(root, 'g', id='v5-construction')
    agent_square(construction, CASE_CENTER, 131, 'designer')
    agent_square(construction, CASE_CENTER, 207, 'authors')
    case_gate(construction, 283, 36, 'Frozen Sources', fill=BLUE_LIGHT, tone=BLUE)

    review = element(root, 'g', id='five-blind-reviewers')
    reviewer_fork(review, 319, 349, 419, (47, 107, 167, 227, 287), 48)
    case_gate(review, 419, 56, 'Majority vote', detail='At least 3 of 5 affirmative votes')

    adjudication = element(root, 'g', id='v5-evidence-and-admission')
    agent_square(adjudication, CASE_CENTER, 493, 'evidence')
    case_gate(adjudication, 569, 42, 'Qualified ground truth', fill=TEAL_LIGHT, tone=TEAL)

    return root


def multi_agent_case_generation_key():
    root = figure(443, 'Benchmark v5 agent key',
                  'The four square icons used in the Benchmark v5 case-generation diagram and their roles.',
                  top=42, width=316, background=None)
    agent_key(root, None, ('designer', 'authors', 'reviewers', 'evidence'), [
        'Five blind reviewers, split 2–2–1',
        'across three model families.',
        'Votes are counted per relationship.',
    ], x=24, y=34)
    return root


def agent_square(parent, center, y, role, *, size=58, seat=None):
    title, _, shape = CASE_AGENTS[role]
    fill, tone = (BLUE_LIGHT, BLUE) if role in ('designer', 'authors') else (VIOLET_LIGHT, VIOLET)
    group = element(parent, 'g', aria_label=f'{title} {seat}' if seat else title)
    panel(group, center - size / 2, y, size, size, fill=fill, radius=8)
    glyph_x = center - 12
    glyph_y = y + (size - 24) / 2 - (2 if seat else 0)
    element(group, 'path', d=shape, transform=f'translate({glyph_x} {glyph_y})',
            stroke=tone, stroke_width=1.7, fill='none', stroke_linejoin='round', stroke_linecap='round')
    if seat:
        badge_x, badge_y = center + size / 2 - 10, y + size - 9
        element(group, 'circle', cx=badge_x, cy=badge_y, r=9, fill=WHITE)
        label(group, badge_x, badge_y + 4, seat, size=11, weight=700, color=tone, anchor='middle')


def agent_key(parent, bottom, roles, notes, *, x=358, y=153):
    group = element(parent, 'g', id='agent-key')
    if bottom is not None:
        element(group, 'line', x1=x - 26, y1=y - 27, x2=x - 26, y2=bottom, stroke=RULE, stroke_width=1.5)
        label(group, x, y, 'Agent key', size=23, weight=700)
    for index, role in enumerate(roles):
        title, details, _ = CASE_AGENTS[role]
        row_y = y + 19 + index * 74
        agent_square(group, x + 19, row_y, role, size=36)
        label(group, x + 47, row_y + 17, title, size=18.5, weight=700)
        for offset, detail in enumerate(details):
            label(group, x + 47, row_y + 39 + 19 * offset, detail, size=16, color=MUTED)
    note_y = y + 25 + len(roles) * 74
    element(group, 'line', x1=x, y1=note_y, x2=x + 254, y2=note_y, stroke=RULE, stroke_width=1.5)
    for offset, note in enumerate(notes):
        label(group, x, note_y + 24 + 22 * offset, note, size=16, color=MUTED)


def case_gate(parent, y, height, title, *, detail=None, fill=SLATE_LIGHT, tone=INK):
    panel(parent, CASE_CENTER - 118, y, 236, height, fill=fill, radius=9)
    label(parent, CASE_CENTER, y + (22 if detail else height / 2 + 6),
          title, size=19, weight=700, color=tone, anchor='middle')
    if detail:
        label(parent, CASE_CENTER, y + 44, detail, size=15.5, color=MUTED, anchor='middle')


def reviewer_fork(parent, top, y, bottom, centers, size):
    upper, lower = y - 14, y + size + 12
    start_x, end_x = centers[0], centers[-1]
    line(parent, f'M{CASE_CENTER} {top} V{upper} M{start_x} {upper} H{end_x}', tone='architecture')
    line(parent, f'M{start_x} {lower} H{end_x}', tone='architecture')
    line(parent, f'M{CASE_CENTER} {lower} V{bottom}', tone='architecture', arrow=True)
    for index, x in enumerate(centers, 1):
        line(parent, f'M{x} {upper} V{y}', tone='architecture', arrow=True)
        line(parent, f'M{x} {y + size} V{lower}', tone='architecture')
        agent_square(parent, x, y, 'reviewers', size=size, seat=index)


def icon(parent, x, y, glyph, color):
    group = element(parent, 'g', transform=f'translate({x} {y})', stroke=color, stroke_width=2,
                    fill='none', stroke_linejoin='round', stroke_linecap='round')
    if glyph == 'document':
        element(group, 'path', d='M2 1 H14 L22 9 V28 H2 Z M14 1 V9 H22 M6 15 H17 M6 21 H17')
    else:
        element(group, 'circle', cx=11, cy=7, r=5)
        element(group, 'path', d='M2 27 V23 A9 9 0 0 1 20 23 V27')


def render_raster(svg, *, png, webp):
    from cairosvg import svg2png

    payload = svg2png(url=str(svg), scale=3)
    if png:
        svg.with_suffix('.png').write_bytes(payload)
    if webp:
        from PIL import Image

        with Image.open(BytesIO(payload)) as raster:
            raster.save(svg.with_suffix('.webp'), lossless=True, method=6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--png', action='store_true', help='Also render 3× PNG with CairoSVG')
    parser.add_argument('--webp', action='store_true', help='Also render 3× lossless WebP with CairoSVG and Pillow')
    parser.add_argument('--output', type=Path, default=HERE)
    args = parser.parse_args()
    reference = json.loads((HERE / 'reference.json').read_text(encoding='utf-8'))
    figures = {
        'methodology-loop': methodology(),
        'autonomous-architecture-research': autonomous_architecture_research(),
        'autonomous-benchmark-authoring': autonomous_benchmark_authoring(),
        'integrated-future-state': integrated_future_state(),
        'multi-source-proof': evidence_example(reference),
        'benchmark-population': population(reference),
        'independent-qualification': qualification(),
        'multi-agent-case-generation': multi_agent_case_generation(),
        'multi-agent-case-generation-key': multi_agent_case_generation_key(),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, root in figures.items():
        svg = args.output / f'{name}.svg'
        ET.indent(root)
        ET.ElementTree(root).write(svg, encoding='utf-8', xml_declaration=True)
        if args.png or args.webp:
            render_raster(svg, png=args.png, webp=args.webp)


if __name__ == '__main__':
    main()
