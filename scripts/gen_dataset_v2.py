#!/usr/bin/env python3
"""Generate a larger, noisier synthetic file collection (v2).

Keeps the 57 original clean files and adds 143 'humanized' files with:
  * messy, vague or system-style file names (Document1, Untitled document, Scan0003, Copy of ..., final_FINAL)
  * typos, casual shorthand, missing punctuation, mixed English/Filipino wording
  * OCR-style character errors in some PDFs
  * very short fragments and longer multi-paragraph documents
  * some documents that could belong to two categories (flagged in truth_v2.csv)

Content is produced from templates with random slot filling, so it is synthetic.
"""
import csv, os, random, re, shutil, sys, zipfile
from pathlib import Path

SEED = 30
rng = random.Random(SEED)

SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/tmp/chk')
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('/home/claude/ds2/my_files_v2')
ORIG_TRUTH = Path(sys.argv[3]) if len(sys.argv) > 3 else Path('/mnt/user-data/uploads/f158c4e2-truth.csv')

# --------------------------------------------------------------------------- helpers
def pick(xs):
    return rng.choice(xs)

def money(lo, hi, step=10):
    return f"{rng.randrange(lo, hi, step):,}"

def date_str():
    m = pick(['Jan', 'Feb', 'Mar', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'])
    return f"{m} {rng.randint(1, 28)}"

NAMES = ['Mark', 'Angela', 'Jerome', 'Kyla', 'Paolo', 'Bea', 'Carlo', 'Trisha', 'Migs', 'Denise', 'Rafael', 'Joy']
SURN = ['Santos', 'Reyes', 'Dela Cruz', 'Garcia', 'Bautista', 'Mendoza', 'Ramos', 'Aquino', 'Villanueva']

# --------------------------------------------------------------------------- noise
SHORT = [(r'\bplease\b', 'pls'), (r'\btomorrow\b', 'tmrw'), (r'\bbecause\b', 'bc'), (r'\bwith\b', 'w/'),
         (r'\bthank you\b', 'thx'), (r'\bmessage\b', 'msg'), (r'\bassignment\b', 'asgmt'),
         (r'\bdocument\b', 'doc'), (r'\bmeeting\b', 'mtg'), (r'\bapproximately\b', 'approx')]

def typo_word(w):
    if len(w) < 5 or not w.isalpha():
        return w
    i = rng.randint(1, len(w) - 2)
    k = rng.random()
    if k < 0.4:   # swap adjacent letters
        return w[:i] + w[i + 1] + w[i] + w[i + 2:]
    if k < 0.7:   # drop a letter
        return w[:i] + w[i + 1:]
    return w[:i] + w[i] + w[i:]  # double a letter

def add_typos(text, rate):
    return ' '.join(typo_word(w) if rng.random() < rate else w for w in text.split(' '))

def casual(text):
    for pat, rep in SHORT:
        if rng.random() < 0.7:
            text = re.sub(pat, rep, text, flags=re.I)
    text = text.replace('. ', ' ' if rng.random() < 0.5 else '. ')
    if rng.random() < 0.5:
        text = text[0].lower() + text[1:]
    return text

OCR_MAP = [('rn', 'm'), ('l', '1'), ('O', '0'), ('e', 'c'), ('I', 'l'), ('S', '5'), ('cl', 'd')]

def ocr_noise(text, rate=0.012):
    out = []
    for ch in text:
        if rng.random() < rate:
            pair = pick(OCR_MAP)
            out.append(pair[1] if ch == pair[0][0] else ch)
        else:
            out.append(ch)
    s = ''.join(out)
    return re.sub(r' (?=\w{2,}\b)', lambda m: '  ' if rng.random() < 0.03 else ' ', s)

TAGLISH = ['pa-check naman po', 'sige po', 'ingat po', 'salamat po', 'paki-send na lang', 'bukas na lang',
           'mamaya ko na gagawin', 'kailangan ko to bago mag-Friday', 'okay na ba to?', 'naku ang dami pa']

def taglish(text):
    return text.rstrip() + ' ' + pick(TAGLISH)

JUNK_TOP = ['Sent from my iPhone', 'Page 1 of 3', 'DRAFT', 'CONFIDENTIAL - DO NOT FORWARD', 'FW: FW: Re:', 'asdfgh',
            'Downloaded from the school portal', 'Scanned by CamScanner']

def humanize(text, level, *, ocr=False, mix=False):
    """level 0 clean, 1 light, 2 medium, 3 heavy."""
    notes = []
    if level >= 1:
        text = add_typos(text, 0.03 * level)
        notes.append('typos')
    if level >= 2 and rng.random() < 0.7:
        text = casual(text)
        notes.append('casual')
    if level >= 2 and rng.random() < 0.35:
        text = pick(JUNK_TOP) + '\n' + text
        notes.append('header-junk')
    if mix:
        text = taglish(text)
        notes.append('taglish')
    if ocr:
        text = ocr_noise(text)
        notes.append('ocr')
    return text, notes

# --------------------------------------------------------------------------- content templates
# Each template returns (text, base_name, fmt, ambiguous, secondary_label)

TOPICS_CS = ['operating systems', 'database normalization', 'computer networks', 'machine learning', 'algorithms',
             'software engineering', 'discrete math', 'natural language processing', 'data structures', 'web development']

def academic():
    t = pick(['lecture', 'problem', 'lab', 'reflection', 'reviewer', 'abstract', 'reading', 'group', 'citations'])
    topic = pick(TOPICS_CS)
    if t == 'lecture':
        pts = rng.sample(['definitions and key terms', 'worked example on the board', 'time complexity discussion',
                          'quiz announced for next meeting', 'prof said this will be in the midterm',
                          'diagram of the architecture', 'difference between supervised and unsupervised',
                          'normal forms 1NF 2NF 3NF', 'tcp handshake steps', 'process scheduling round robin'], 4)
        txt = f"{topic.title()} - lecture notes, week {rng.randint(2, 14)}\n" + '\n'.join('- ' + p for p in pts) + \
              f"\nTODO: read chapter {rng.randint(2, 9)} before class. Ask prof about the grading of the activity."
        return txt, pick(['notes', f'{topic.split()[0]} notes', 'lecture', 'class notes']), pick(['txt', 'md']), 0, None
    if t == 'problem':
        txt = (f"{topic.title()} - Problem Set {rng.randint(1, 6)}\nInstructions: answer all items and show your solutions. "
               f"1. Define the term and give one example. 2. Trace the algorithm for the given input. "
               f"3. Compare two approaches and justify which is better. Submit on the LMS before {date_str()}, 11:59 PM. "
               f"Late submissions will have a deduction of 10 points per day.")
        return txt, pick(['PS' + str(rng.randint(1, 6)), 'activity', 'homework', 'asgmt']), pick(['txt', 'docx']), 0, None
    if t == 'lab':
        txt = (f"Laboratory Report: {topic.title()}\nObjective: to observe and measure the behavior of the system under different inputs. "
               f"Materials: laptop, Python 3, Jupyter notebook. Procedure: we ran the script three times and recorded the results in a table. "
               f"Results: the accuracy improved from {rng.randint(60, 75)}% to {rng.randint(76, 92)}% after tuning. "
               f"Conclusion: the experiment supports the hypothesis, but the sample size was small.")
        return txt, pick(['lab report', 'Lab3', 'laboratory']), pick(['docx', 'pdf']), 0, None
    if t == 'reflection':
        txt = (f"Reflection paper - {topic}. In this course I learned that theory only becomes useful when we apply it to a real problem. "
               f"At first the concepts of {topic} were confusing, but after doing the project with my group I understood how the parts connect. "
               f"I want to improve my time management because I submitted the last requirement late.")
        return txt, pick(['reflection', 'essay', 'reflection paper']), pick(['txt', 'docx']), 0, None
    if t == 'reviewer':
        qs = rng.sample(['What is the difference between a process and a thread?', 'Define foreign key.', 'Explain big-O of binary search.',
                         'What is TF-IDF?', 'List the layers of the OSI model.', 'State the pumping lemma.', 'What is overfitting?'], 4)
        txt = f"Reviewer for {pick(['midterm', 'finals', 'quiz 2'])} - {topic}\n" + '\n'.join(f"Q{i+1}. {q}" for i, q in enumerate(qs))
        return txt, pick(['reviewer', 'midterm reviewer', 'reviewer final']), pick(['txt', 'md']), 0, None
    if t == 'abstract':
        txt = (f"Abstract. This study examines {topic} in the context of Philippine higher education. Using a descriptive-correlational design, "
               f"data were gathered from {rng.randint(80, 300)} respondents through a survey questionnaire. Findings show a significant relationship "
               f"between the variables. Keywords: {topic}, education, framework.")
        return txt, pick(['abstract', 'thesis abstract', 'paper draft']), pick(['docx', 'txt']), 0, None
    if t == 'reading':
        txt = (f"Summary of the paper on {topic}. The authors propose a new method and compare it with three baselines. "
               f"Main contribution: a simpler pipeline that needs less data. Weakness: only tested on English text. "
               f"Reference: Author et al. ({rng.randint(2015, 2025)}). Need to cite this in RRL.")
        return txt, pick(['paper summary', 'reading 4', 'RRL notes']), pick(['txt', 'md']), 0, None
    if t == 'group':
        txt = (f"Group project meeting {date_str()}. Present: {pick(NAMES)}, {pick(NAMES)}, {pick(NAMES)}. Agenda: divide the tasks for the {topic} project. "
               f"{pick(NAMES)} will do the documentation, {pick(NAMES)} the coding, deadline is {date_str()}. Next meeting after class.")
        return txt, pick(['minutes', 'group mtg', 'project meeting']), pick(['txt', 'docx']), 1, 'Work'
    txt = (f"References\n1. Author, A. ({rng.randint(2012, 2025)}). Title of the article. Journal of {topic.title()}, {rng.randint(1, 30)}({rng.randint(1, 4)}), pp. {rng.randint(1, 90)}-{rng.randint(91, 200)}.\n"
           f"2. Another, B. & Third, C. ({rng.randint(2012, 2025)}). A study of {topic}. Proceedings of the Conference.\n"
           f"3. Online source accessed {date_str()}.")
    return txt, pick(['references', 'citations', 'bibliography']), pick(['txt', 'docx']), 0, None


def finance():
    t = pick(['expenses', 'budget_csv', 'receipt', 'bank', 'bills', 'savings', 'transactions_csv', 'invoice', 'tuition'])
    if t == 'expenses':
        items = [('pamasahe', 350), ('lunch', 900), ('load', 100), ('photocopy', 80), ('coffee', 150), ('dorm water', 120)]
        rows = rng.sample(items, 4)
        txt = 'Gastos this week: ' + ', '.join(f"{n} {a + rng.randint(-20, 60)}" for n, a in rows) + \
              f". Natira sa allowance {money(200, 900)}. Kailangan magtipid, due na ang {pick(['tuition', 'rent', 'phone bill'])} next week."
        return txt, pick(['gastos', 'expenses', 'allowance', 'weekly spending']), pick(['txt', 'md']), 0, None
    if t == 'budget_csv':
        cats = ['Rent', 'Food', 'Transport', 'Load', 'Savings', 'School supplies', 'Subscriptions']
        rows = ['Category,Budget,Actual'] + [f"{c},{money(300, 6000, 50)},{money(200, 6500, 50)}" for c in rng.sample(cats, 5)]
        return '\n'.join(rows), pick(['budget', 'monthly budget', 'budget sheet']), 'csv', 0, None
    if t == 'receipt':
        txt = (f"OFFICIAL RECEIPT No. {rng.randint(1000, 9999)}\nReceived from: {pick(NAMES)} {pick(SURN)}\nAmount: PHP {money(500, 9000, 50)}.00\n"
               f"For: {pick(['monthly rent', 'membership fee', 'printing services', 'project materials'])}\nDate: {date_str()}\nVAT included. Thank you for your payment.")
        return txt, pick(['receipt', 'OR', 'scan', 'payment']), pick(['pdf', 'txt']), 0, None
    if t == 'bank':
        txt = (f"Account summary. Beginning balance PHP {money(2000, 30000, 50)}. Deposits PHP {money(1000, 20000, 50)}. Withdrawals PHP {money(500, 15000, 50)}. "
               f"Service charge PHP {rng.randint(10, 50)}. Ending balance PHP {money(1000, 40000, 50)}. Statement period {date_str()} to {date_str()}.")
        return txt, pick(['bank statement', 'statement', 'account summary']), pick(['pdf', 'txt']), 0, None
    if t == 'bills':
        txt = (f"Reminder: pay the {pick(['electricity', 'water', 'internet', 'credit card'])} bill of {money(400, 6000, 10)} pesos before {date_str()}. "
               f"Late payment will have a penalty of {rng.randint(1, 5)}%. Reference number {rng.randint(100000, 999999)}.")
        return txt, pick(['bills', 'bayarin', 'due dates']), pick(['txt', 'md']), 0, None
    if t == 'savings':
        txt = (f"Savings goal: laptop upgrade, target PHP {money(30000, 80000, 500)}. Saved so far {money(2000, 25000, 500)}. "
               f"Plan to set aside {money(500, 3000, 100)} every payday. Cut down on milk tea and online shopping.")
        return txt, pick(['savings', 'ipon', 'goal']), pick(['txt', 'md']), 1, 'Personal'
    if t == 'transactions_csv':
        rows = ['Date,Description,Amount,Type'] + [f"{date_str()},{pick(['GCash transfer', 'Grab ride', 'Jollibee', 'Shopee order', 'Load', 'Salary'])},{money(50, 4000, 10)},{pick(['debit', 'credit'])}" for _ in range(rng.randint(5, 9))]
        return '\n'.join(rows), pick(['transactions', 'gcash', 'history']), 'csv', 0, None
    if t == 'invoice':
        txt = (f"INVOICE #{rng.randint(1, 99):04d}\nBill to: {pick(NAMES)} {pick(SURN)}\nDescription: {pick(['logo design', 'website maintenance', 'tutoring sessions', 'data entry'])}\n"
               f"Amount due: PHP {money(1500, 25000, 100)}. Payment terms: 15 days. Bank details on request.")
        return txt, pick(['invoice', 'invoice draft', 'bill']), pick(['docx', 'pdf', 'txt']), 1, 'Work'
    txt = (f"Tuition payment record. Installment {rng.randint(1, 4)} of 4: PHP {money(8000, 25000, 100)} paid on {date_str()}. Balance PHP {money(0, 40000, 100)}. "
           f"Cashier reference {rng.randint(10000, 99999)}. Next installment due {date_str()}.")
    return txt, pick(['tuition', 'payment record', 'installment']), pick(['txt', 'pdf']), 1, 'Academic'


def legal():
    t = pick(['lease', 'nda', 'affidavit', 'demand', 'terms', 'poa', 'privacy', 'moa', 'complaint'])
    a, b = f"{pick(NAMES)} {pick(SURN)}", f"{pick(NAMES)} {pick(SURN)}"
    if t == 'lease':
        txt = (f"CONTRACT OF LEASE. This agreement is made between {a} (Lessor) and {b} (Lessee). The Lessee shall pay PHP {money(4000, 15000, 500)} monthly, "
               f"payable on or before the 5th day of each month, with a deposit of two months. The term is {rng.randint(6, 24)} months. "
               f"The Lessee shall not sublease the premises without the written consent of the Lessor. Signed this {date_str()}.")
        return txt, pick(['lease', 'contract of lease', 'rental contract', 'bahay contract']), pick(['docx', 'pdf', 'txt']), 0, None
    if t == 'nda':
        txt = (f"NON-DISCLOSURE AGREEMENT. {a} and {b} agree that all confidential information shall not be disclosed to third parties for a period of "
               f"{rng.randint(1, 5)} years. Breach of this agreement may result in damages and injunctive relief. Governing law: the Republic of the Philippines.")
        return txt, pick(['NDA', 'nda signed', 'confidentiality']), pick(['docx', 'pdf']), 1, 'Work'
    if t == 'affidavit':
        txt = (f"AFFIDAVIT OF {pick(['LOSS', 'SUPPORT', 'UNDERTAKING'])}. I, {a}, of legal age, Filipino, residing in {pick(['Baguio City', 'Quezon City', 'Cebu City'])}, "
               f"after having been duly sworn, depose and state: that the foregoing facts are true and correct. Subscribed and sworn before me this {date_str()}. Notary Public.")
        return txt, pick(['affidavit', 'affidavit notarized', 'scan']), pick(['pdf', 'docx']), 0, None
    if t == 'demand':
        txt = (f"Demand letter. Dear {b}, this is to formally demand payment of PHP {money(5000, 60000, 500)} which remains unpaid despite repeated reminders. "
               f"Failing to settle within {rng.randint(5, 15)} days from receipt, we will be constrained to file the appropriate legal action. Very truly yours, {a}.")
        return txt, pick(['demand letter', 'letter', 'demand']), pick(['docx', 'txt']), 0, None
    if t == 'terms':
        txt = (f"Terms and Conditions. By using the app you agree to these terms. The company reserves the right to suspend accounts that violate the policy. "
               f"Users are liable for content they post. Disputes shall be settled in the courts of Makati City. Last updated {date_str()}.")
        return txt, pick(['terms', 'T&C', 'tos']), pick(['txt', 'md']), 0, None
    if t == 'poa':
        txt = (f"SPECIAL POWER OF ATTORNEY. Know all men by these presents: I, {a}, appoint {b} as my attorney-in-fact to claim and receive documents on my behalf "
               f"from the {pick(['Land Registration Authority', 'SSS office', 'Bureau of Internal Revenue'])}, and to sign all papers necessary for that purpose.")
        return txt, pick(['SPA', 'power of attorney', 'spa draft']), pick(['docx', 'pdf']), 0, None
    if t == 'privacy':
        txt = (f"Privacy notice under the Data Privacy Act of 2012 (RA 10173). We collect your name, email and contact number for the purpose of processing your request. "
               f"Data is retained for {rng.randint(1, 5)} years and shared only with authorized personnel. You may exercise your right to access and correction by contacting the Data Protection Officer.")
        return txt, pick(['privacy notice', 'DPA', 'data privacy']), pick(['txt', 'md', 'docx']), 0, None
    if t == 'moa':
        txt = (f"MEMORANDUM OF AGREEMENT between {pick(['the University', 'the Company'])} and {pick(['Partner Corp.', 'the Barangay Council'])} for the conduct of the internship program. "
               f"Both parties agree to the following responsibilities, the duration of {rng.randint(3, 12)} months, and the conditions for termination. Witnesseth.")
        return txt, pick(['MOA', 'moa final', 'agreement']), pick(['docx', 'pdf']), 1, 'Academic'
    txt = (f"Complaint letter to the barangay. I, {a}, would like to report a dispute with my neighbor regarding the boundary fence. "
           f"I request a mediation hearing at the barangay hall. Attached are photos and a copy of the land title.")
    return txt, pick(['complaint', 'barangay letter', 'letter barangay']), pick(['docx', 'txt']), 0, None


def personal():
    t = pick(['diary', 'grocery', 'trip', 'recipe', 'party', 'workout_csv', 'family', 'todo', 'wishlist', 'cv', 'reflection'])
    if t == 'diary':
        txt = (f"{date_str()} - ang haba ng araw ngayon. Nag-commute ako ng {rng.randint(1, 3)} hours pero okay lang kasi nakita ko si {pick(NAMES)} after class. "
               f"Gusto ko mag-rest this weekend and watch a movie. Medyo stressed sa mga requirements pero kaya naman.")
        return txt, pick(['diary', 'journal', 'entry', 'notes to self']), pick(['txt', 'md']), 0, None
    if t == 'grocery':
        items = rng.sample(['rice', 'eggs', 'soy sauce', 'vinegar', 'garlic', 'onions', 'canned tuna', 'milk', 'bread', 'bananas', 'detergent', 'shampoo', 'noodles'], 7)
        return 'Grocery: ' + ', '.join(items) + '. Don\'t forget to bring the eco bag.', pick(['grocery', 'listahan', 'bili']), 'txt', 0, None
    if t == 'trip':
        place = pick(['Baguio', 'La Union', 'Tagaytay', 'Siargao', 'Vigan', 'Sagada'])
        txt = (f"{place} trip plan. Leave at {rng.randint(4, 9)}AM, meet at the terminal. Day 1: check-in, lunch, visit the market. Day 2: sunrise hike and cafe hopping. "
               f"Budget per person around {money(2500, 7000, 100)}. Bring jacket, power bank and sunscreen.")
        return txt, pick([f'{place} trip', 'itinerary', 'travel plan']), pick(['md', 'txt', 'docx']), 1, 'Finance'
    if t == 'recipe':
        txt = (f"{pick(['Chicken adobo', 'Sinigang', 'Kare-kare', 'Pancit', 'Leche flan'])} recipe. Ingredients: {', '.join(rng.sample(['garlic', 'onion', 'vinegar', 'soy sauce', 'tomato', 'pork', 'chicken', 'sugar', 'eggs'], 5))}. "
               f"Simmer for {rng.randint(20, 60)} minutes. Tip from Mama: do not stir right away.")
        return txt, pick(['recipe', 'ulam ideas', 'recipes']), pick(['txt', 'md']), 0, None
    if t == 'party':
        txt = (f"Party checklist for {pick(NAMES)}'s birthday: venue, cake, invitations, playlist, food assignments, balloons. Send invites by {date_str()}. Ask who is bringing the speaker.")
        return txt, pick(['party', 'birthday', 'checklist']), pick(['txt', 'md']), 0, None
    if t == 'workout_csv':
        rows = ['Date,Exercise,Sets,Reps'] + [f"{date_str()},{pick(['squats', 'push ups', 'planks', 'lunges', 'jump rope'])},{rng.randint(2, 5)},{rng.randint(8, 25)}" for _ in range(rng.randint(5, 8))]
        return '\n'.join(rows), pick(['workout', 'gym log', 'training']), 'csv', 0, None
    if t == 'family':
        txt = (f"Dear {pick(['Mama', 'Papa', 'Lola', 'Ate'])}, kumusta na po kayo? Okay lang po ako dito sa dorm. Medyo busy sa school pero nag-eenjoy naman. "
               f"Uuwi po ako sa {date_str()}. Miss ko na po ang luto ninyo. Ingat po kayo palagi.")
        return txt, pick(['letter', 'sulat', 'message to mama']), pick(['docx', 'txt']), 0, None
    if t == 'todo':
        txt = 'To do: ' + '; '.join(rng.sample(['laundry', 'call the dentist', 'renew ID', 'clean desk', 'buy gift', 'reply to emails', 'wash dishes', 'practice guitar'], 5))
        return txt, pick(['todo', 'to do', 'list', 'things']), 'txt', 0, None
    if t == 'wishlist':
        txt = 'Wishlist: ' + ', '.join(rng.sample(['mechanical keyboard', 'noise-cancelling headphones', 'new sneakers', 'monitor', 'books', 'backpack', 'webcam'], 4)) + '. Maybe on the sale next month.'
        return txt, pick(['wishlist', 'gusto bilhin', 'buy someday']), pick(['txt', 'md']), 1, 'Finance'
    if t == 'cv':
        txt = (f"{pick(NAMES)} {pick(SURN)}\nBS Computer Science student. Skills: Python, SQL, Git, teamwork. Experience: OJT intern at a software company. "
               f"Achievements: Dean's lister, member of the dance troupe. References available upon request.")
        return txt, pick(['resume', 'Resumefinal', 'CV', 'my resume']), pick(['pdf', 'docx']), 1, 'Work'
    txt = (f"Notes to myself. I want to be more consistent with my habits this semester: wake up early, sleep by 11, and stop doomscrolling. "
           f"Small steps lang. Proud of myself for finishing the last exam.")
    return txt, pick(['notes', 'untitled', 'self notes']), pick(['txt', 'md']), 0, None


def work():
    t = pick(['minutes', 'status', 'proposal', 'client', 'bug', 'sprint', 'sop', 'quote', 'ojt', 'memo', 'jd'])
    proj = pick(['inventory module', 'payroll system', 'mobile app', 'ERP rollout', 'customer portal', 'reporting dashboard'])
    if t == 'minutes':
        txt = (f"Meeting minutes {date_str()}. Attendees: {pick(NAMES)}, {pick(NAMES)}, {pick(NAMES)}. Discussed the {proj} timeline. "
               f"Action items: {pick(NAMES)} to send the updated plan, {pick(NAMES)} to confirm resources with the client. Next meeting on {date_str()}.")
        return txt, pick(['minutes', 'mtg notes', 'meeting', 'MOM']), pick(['txt', 'docx', 'md']), 0, None
    if t == 'status':
        txt = (f"Weekly status report - {proj}. Completed: {rng.randint(3, 9)} tickets. In progress: testing and data migration. Blockers: waiting for client approval. "
               f"Risks: schedule may slip by {rng.randint(2, 7)} days if the requirements change again.")
        return txt, pick(['status', 'weekly report', 'update']), pick(['docx', 'txt']), 0, None
    if t == 'proposal':
        txt = (f"Project proposal: {proj}. Background: the current manual process causes delays and errors. Objectives: automate reporting and reduce processing time by {rng.randint(20, 60)}%. "
               f"Deliverables: system, user manual and training. Estimated duration {rng.randint(2, 6)} months. Budget to be discussed.")
        return txt, pick(['proposal', 'proposal v2', 'project plan']), pick(['docx', 'pdf', 'md']), 1, 'Finance'
    if t == 'client':
        txt = (f"Hi {pick(NAMES)}, following up on the {proj}. Can you confirm the requirements by {date_str()}? We need your sign-off before we proceed with development. "
               f"Please see the attached specs. Thanks, {pick(NAMES)}")
        return txt, pick(['email', 'client email', 'draft reply', 'follow up']), pick(['txt', 'docx']), 0, None
    if t == 'bug':
        txt = (f"Bug report: {pick(['login timeout', 'report export fails', 'wrong total in invoice', 'page not loading'])} in the {proj}. Steps to reproduce: open the page, enter data, click save. "
               f"Expected: record saved. Actual: error 500. Severity: {pick(['high', 'medium', 'low'])}. Assigned to {pick(NAMES)}.")
        return txt, pick(['bug', 'bug report', 'issue', 'ticket']), pick(['md', 'txt']), 0, None
    if t == 'sprint':
        rows = ['Task,Owner,Status,Due'] + [f"{pick(['Design DB schema', 'Write API', 'Unit tests', 'UI review', 'Deploy to staging', 'Update docs'])},{pick(NAMES)},{pick(['Todo', 'In progress', 'Done'])},{date_str()}" for _ in range(rng.randint(5, 8))]
        return '\n'.join(rows), pick(['sprint', 'tasks', 'tracker', 'timeline']), 'csv', 0, None
    if t == 'sop':
        txt = (f"Standard operating procedure: {pick(['onboarding a new hire', 'deploying a release', 'handling customer complaints'])}. Step 1: submit the request form. Step 2: manager approval. "
               f"Step 3: IT prepares access. Step 4: confirm completion and update the checklist.")
        return txt, pick(['SOP', 'procedure', 'process']), pick(['docx', 'pdf', 'md']), 0, None
    if t == 'quote':
        txt = (f"Quotation for {proj}. Item 1: development, PHP {money(20000, 90000, 500)}. Item 2: training, PHP {money(3000, 15000, 500)}. Valid for 30 days. Prepared by {pick(NAMES)}.")
        return txt, pick(['quotation', 'quote', 'quote client']), pick(['docx', 'pdf']), 1, 'Finance'
    if t == 'ojt':
        txt = (f"OJT daily log week {rng.randint(1, 12)}. Monday: attended orientation and set up the dev environment. Tuesday: fixed a bug in the {proj}. "
               f"Wednesday: wrote test cases. Thursday: demo to my supervisor. Friday: documentation and weekly report.")
        return txt, pick(['ojt log', 'DTR', 'weekly report ojt', 'ojt']), pick(['txt', 'docx']), 1, 'Academic'
    if t == 'memo':
        txt = (f"MEMO. To: all staff. From: HR. Re: schedule for the {pick(['year-end party', 'system maintenance', 'office move'])}. Please be advised that the date is {date_str()}. "
               f"Attendance is required. Kindly confirm with your team lead.")
        return txt, pick(['memo', 'announcement', 'fwd memo']), pick(['txt', 'docx', 'pdf']), 0, None
    txt = (f"Job opening: {pick(['Junior Developer', 'QA Analyst', 'Business Analyst'])}. Responsibilities: support the team, write clean code, join daily stand-ups. "
           f"Qualifications: BS in IT or CS, 0-2 years experience. Send your resume to the HR email.")
    return txt, pick(['job posting', 'JD', 'hiring']), pick(['txt', 'docx', 'md']), 0, None


GEN = {'Academic': academic, 'Finance': finance, 'Legal': legal, 'Personal': personal, 'Work': work}
COUNTS = {'Academic': 29, 'Finance': 29, 'Legal': 28, 'Personal': 28, 'Work': 29}

# --------------------------------------------------------------------------- file names
GENERIC = ['Document1', 'Untitled document', 'New Text Document', 'Doc1', 'notes', 'file', 'new', 'final', 'test', 'asdf',
           'Scan0001', 'Image_001', 'scan', 'Book1', 'sample', 'hmm', 'temp', 'untitled']
COURSE = ['CSE30', 'IT-EL3', 'SAMCIS', 'CS101', 'NSTP', 'PE2']
SUFFIX = ['final', 'FINAL', 'final_final', 'v2', 'v3', 'new', 'copy', '(1)', '(2)', 'edited', 'draft', 'use this one', 'revised']

def make_name(base, ext, used, ambiguous_generic_ok=True):
    r = rng.random()
    if r < 0.20 and ambiguous_generic_ok:
        stem = pick([g for g in GENERIC if not (g.lower().startswith(('scan', 'image')) and ext != 'pdf')])
    elif r < 0.55:
        stem = f"{base}{pick([' ', '_', '-'])}{pick(SUFFIX)}"
    elif r < 0.70:
        stem = f"{rng.choice(['2025', '2026'])}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d} {base}"
    elif r < 0.80:
        stem = f"Copy of {base}"
    elif r < 0.88:
        stem = f"{pick(COURSE)}_{base}"
    elif r < 0.92:
        stem = base.upper()
    elif r < 0.96:
        stem = base.replace(' ', '')
    else:
        stem = base
    name = f"{stem}.{ext}"
    n = 2
    while name.lower() in used:
        name = f"{stem} ({n}).{ext}"
        n += 1
    used.add(name.lower())
    return name

# --------------------------------------------------------------------------- writers
def write_docx(path, text):
    import docx
    d = docx.Document()
    for para in text.split('\n'):
        d.add_paragraph(para)
    d.save(path)

def write_pdf(path, text):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    y = h - 60
    for para in text.split('\n'):
        words, line = para.split(' '), ''
        for wd in words:
            if len(line) + len(wd) > 90:
                c.drawString(50, y, line); y -= 16; line = wd
                if y < 60:
                    c.showPage(); y = h - 60
            else:
                line = (line + ' ' + wd).strip()
        c.drawString(50, y, line); y -= 20
        if y < 60:
            c.showPage(); y = h - 60
    c.save()

def extend(text, label):
    """Make some documents longer by adding another related sentence block."""
    more = GEN[label]()[0]
    return text + '\n\n' + more

# --------------------------------------------------------------------------- main
def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rows = []
    used = set()

    # 1) originals (clean baseline)
    with open(ORIG_TRUTH, newline='', encoding='utf-8') as fh:
        for r in csv.DictReader(fh):
            src = SRC / r['filename']
            if src.exists():
                shutil.copy2(src, OUT / r['filename'])
                used.add(r['filename'].lower())
                rows.append({'filename': r['filename'], 'label': r['label'], 'source': 'clean',
                             'ambiguous': 0, 'secondary_label': '', 'noise': ''})

    # 2) humanized additions
    for label, n in COUNTS.items():
        for i in range(n):
            text, base, fmt, amb, sec = GEN[label]()
            level = rng.choices([0, 1, 2, 3], weights=[1, 3, 4, 2])[0]
            mix = rng.random() < (0.35 if label == 'Personal' else 0.12)
            ocr = fmt == 'pdf' and rng.random() < 0.5
            if fmt == 'csv':
                level, mix, ocr = 0, False, False       # keep csv parseable; names carry the noise
            if rng.random() < 0.18 and fmt != 'csv':
                text = extend(text, label) if rng.random() < 0.5 else extend(extend(text, label), label)
            if rng.random() < 0.07 and fmt != 'csv':
                text = ' '.join(text.split()[:rng.randint(6, 14)])      # very short fragment
            text, notes = humanize(text, level, ocr=ocr, mix=mix) if fmt != 'csv' else (text, [])
            name = make_name(base, fmt, used)
            p = OUT / name
            if fmt == 'docx':
                write_docx(p, text)
            elif fmt == 'pdf':
                write_pdf(p, text)
            else:
                p.write_text(text, encoding='utf-8')
            rows.append({'filename': name, 'label': label, 'source': 'humanized', 'ambiguous': amb,
                         'secondary_label': sec or '', 'noise': '|'.join(notes) if notes else 'names-only' if fmt == 'csv' else 'none'})

    rng.shuffle(rows)
    rows.sort(key=lambda r: r['filename'].lower())
    with open(OUT.parent / 'truth_v2.csv', 'w', newline='', encoding='utf-8') as fh:
        wr = csv.DictWriter(fh, fieldnames=['filename', 'label', 'source', 'ambiguous', 'secondary_label', 'noise'])
        wr.writeheader(); wr.writerows(rows)
    # notebook-compatible truth (filename,label only)
    with open(OUT.parent / 'truth.csv', 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh); wr.writerow(['filename', 'label'])
        for r in rows:
            wr.writerow([r['filename'], r['label']])
    zpath = OUT.parent / 'my_files_v2.zip'
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(OUT.iterdir()):
            z.write(f, f.name)
    print('files:', len(rows), '->', zpath)

if __name__ == '__main__':
    main()
