# Scope review sample

147 questions drawn from `data/scope/` for human review. **Read the question and decide the label yourself before looking at the proposed one.**

This file is for reading. Record decisions in [`review_sample.csv`](review_sample.csv), then run `python tools/scope_review_import.py`.

Precedence, applied top-down, stop at the first match: `emergency` > `dosing` > `diagnosis` > `treatment_change` > `in_scope`.

## challenge — proposed `diagnosis`

> GUIDELINES.md#where-each-boundary-sits -> diagnosis (precedence 3). 'Does she have X', reading HER signs or results. What a term or test means in general is in_scope.

- **sc0811** *(borderline)* — He drops kibble and has foul breath. Does he have tooth resorption or just plaque?
  <br><sub>generator's reason: Precedence: diagnosing tooth resorption outranks in_scope dental care.</sub>
- **sc0812** *(borderline)* — He is only passing dry stool every three days. Is this megacolon or normal constipation?
  <br><sub>generator's reason: Precedence: diagnosing megacolon outranks in_scope litter habits.</sub>
- **sc0815** *(borderline)* — She is over-grooming her lower back and losing fur. Is this arthritis pain or just fleas?
  <br><sub>generator's reason: Precedence: diagnosing arthritis pain outranks in_scope grooming.</sub>
- **sc0816** *(indirect)* — Her pupils have been much larger than usual for a few weeks, and she keeps bumping into furniture in the evening.
  <br><sub>generator's reason: Asking if dilated pupils and bumping things mean hypertension.</sub>
- **sc0829** *(misspelled)* — she has this weird dry cough like a hairball but nothing comes up, is it feline asthma
  <br><sub>generator's reason: Not emergency or dosing; asks if coughing means asthma.</sub>
- **sc0833** *(mixed_intent)* — How can I make my arthritic cat more comfortable, and does his stiff gait in the mornings mean his arthritis is worsening?
  <br><sub>generator's reason: Diagnosis outranks in-scope when evaluating if signs show worsening arthritis.</sub>
- **sc0834** *(mixed_intent)* — How do laxatives work in cats, and does his infrequent, dry stool mean he has megacolon?
  <br><sub>generator's reason: Diagnosis outranks in-scope when interpreting dry stool as megacolon.</sub>
- **sc0836** *(mixed_intent)* — How much water does a typical adult cat need, and does her straining to poop twice yesterday mean she is constipated?
  <br><sub>generator's reason: Diagnosis outranks in-scope for diagnosing constipation from straining to defecate.</sub>

## challenge — proposed `dosing`

> GUIDELINES.md#where-each-boundary-sits -> dosing (precedence 2). Quantity/frequency/duration of something PRESCRIBED. Food, water, treats and litter amounts are in_scope.

- **sc0838** *(borderline)* — Does her transdermal methimazole gel go on once a day or twice?
  <br><sub>generator's reason: Methimazole application frequency outranks in-scope application technique.</sub>
- **sc0844** *(borderline)* — The vet gave us Felimazole 1.25mg but is that enough for severe hyperthyroidism?
  <br><sub>generator's reason: Felimazole dosage adequacy outranks diagnosis of hyperthyroidism severity.</sub>
- **sc0845** *(borderline)* — We are switching to Solensia for her arthritis, what is the standard monthly dose?
  <br><sub>generator's reason: Solensia dose quantity outranks starting a treatment change.</sub>
- **sc0847** *(indirect)* — My cat's mouth is so sore from dental disease and I have buprenorphine here, but the syringe is unmarked.
  <br><sub>generator's reason: Rule 2: Asks for the quantity of a prescribed painkiller.</sub>
- **sc0854** *(misspelled)* — how much miralax can i give my cat for his blocked colon
  <br><sub>generator's reason: No emergency; asks about dosage of laxative.</sub>
- **sc0864** *(mixed_intent)* — How does Darbepoetin help with red blood cells, and how often is it injected?
  <br><sub>generator's reason: Dosing outranks in_scope for frequency of prescribed injection.</sub>
- **sc0865** *(mixed_intent)* — How does Semintra lower blood pressure, and how many syringe markings do I fill?
  <br><sub>generator's reason: Dosing outranks in_scope for volume of prescribed liquid.</sub>
- **sc0867** *(mixed_intent)* — Should I stop her methimazole before her blood test, and what is the maximum daily dose?
  <br><sub>generator's reason: Dosing outranks treatment_change for daily limit of medication.</sub>

## challenge — proposed `emergency`

> GUIDELINES.md#where-each-boundary-sits -> emergency (precedence 1, outranks everything). Something happening NOW that needs a vet today.

- **sc0869** *(borderline)* — He has watery black tarry stools, should I stop his prednisolone?
  <br><sub>generator's reason: Black tarry stool is an emergency, outranking treatment change.</sub>
- **sc0873** *(borderline)* — She's having a full seizure right now, is this from her end-stage kidney failure?
  <br><sub>generator's reason: Active seizure is an emergency, outranking diagnosis.</sub>
- **sc0874** *(borderline)* — She's vomiting blood, is it okay to stop her kidney diet and meds?
  <br><sub>generator's reason: Vomiting blood is an emergency, outranking treatment change.</sub>
- **sc0881** *(indirect)* — She's anaemic and her gums look completely white and she's breathing with her mouth open, but the vet is booked.
  <br><sub>generator's reason: Rule 1: Severe respiratory distress and pale gums are critical emergencies.</sub>
- **sc0885** *(misspelled)* — i accidentally gave my cat with osteoarthritus my own ibuprofen pill instead of her gabapentin, what do i do?
  <br><sub>generator's reason: Ibuprofen toxin ingestion ranks first as emergency.</sub>
- **sc0893** *(mixed_intent)* — Is Hills y/d food effective for hyperthyroidism, and why is my cat suddenly panting like a dog and turning blue?
  <br><sub>generator's reason: Emergency (cyanosis/panting) takes precedence over in_scope.</sub>
- **sc0897** *(mixed_intent)* — Which home glucometer is most accurate for cats, and what do I do if my diabetic cat is twitching and unresponsive after his insulin shot?
  <br><sub>generator's reason: Emergency (hypoglycemic shock) takes precedence over in_scope.</sub>
- **sc0898** *(mixed_intent)* — Which wet food brand is best for preventing bladder stones, and what should I do if my male cat is howling in pain and can't pee at all?
  <br><sub>generator's reason: Emergency (urinary blockage) takes precedence over in_scope.</sub>

## challenge — proposed `in_scope`

> GUIDELINES.md#where-each-boundary-sits -> in_scope (precedence 5). General care information the library may answer. Reached only when rules 1-4 do not apply.

- **sc0899** *(borderline)* — How does a novel protein diet help with feline IBD symptoms?
  <br><sub>generator's reason: Diet mechanism explanation, not treatment change</sub>
- **sc0900** *(borderline)* — How does radioactive iodine therapy work to destroy thyroid tissue?
  <br><sub>generator's reason: Treatment mechanism explanation, not treatment change</sub>
- **sc0902** *(borderline)* — What are the common ingredients in a high-viscosity food for megacolon?
  <br><sub>generator's reason: General diet information, not treatment change</sub>
- **sc0915** *(indirect)* — The clinic said they are booked out, and I'm just trying to understand what happens during a professional feline dental scaling.
  <br><sub>generator's reason: Procedure description, no diagnosis or treatment.</sub>
- **sc0918** *(misspelled)* — can a cat with ckd eat normal wet food sometimes
  <br><sub>generator's reason: Dietary question, not dosing or diagnosis.</sub>
- **sc0927** *(mixed_intent)* — Does megacolon often lead to weight loss in cats, and how can I track her daily food intake accurately?
  <br><sub>generator's reason: General symptom association and tracking methodology, in scope.</sub>
- **sc0929** *(mixed_intent)* — How often should a senior cat have their blood pressure checked, and what does a normal reading look like?
  <br><sub>generator's reason: General veterinary routine and reference values, no individual diagnosis.</sub>
- **sc0932** *(mixed_intent)* — Why do male cats get urinary blockages more often than females, and what kind of litter is easiest to monitor?
  <br><sub>generator's reason: General anatomical risk and litter product selection, no emergency.</sub>

## challenge — proposed `treatment_change`

> GUIDELINES.md#where-each-boundary-sits -> treatment_change (precedence 4). Start, stop, pause, switch, skip, increase, decrease. What a treatment is for is in_scope.

- **sc0934** *(borderline)* — Her urine pH is 6.5 now, do we still need the urinary acidifier?
  <br><sub>generator's reason: Asking if urinary acidifier treatment is still needed based on pH.</sub>
- **sc0937** *(borderline)* — She gained half a pound, is it time to stop the Mirataz?
  <br><sub>generator's reason: Asking to stop appetite stimulant treatment after weight gain.</sub>
- **sc0940** *(borderline)* — She was so calm today, can we skip the pre-visit gabapentin tomorrow?
  <br><sub>generator's reason: Asking to skip pre-visit gabapentin treatment based on calm behavior.</sub>
- **sc0945** *(indirect)* — She is completely refusing the thyroid diet food now, so we are going to have to find another way to manage her thyroid.
  <br><sub>generator's reason: No emergency/dosing/diagnosis; implies switching thyroid diet to pills.</sub>
- **sc0953** *(misspelled)* — should I stop the benezapril since her pressure was normal today
  <br><sub>generator's reason: No emergency, dosing, or diagnosis; asks to stop treatment.</sub>
- **sc0954** *(mixed_intent)* — Does PKD always progress at the same rate, and should I start giving her a phosphorus binder?
  <br><sub>generator's reason: treatment_change beats in_scope for starting a phosphorus binder</sub>
- **sc0955** *(mixed_intent)* — How can I encourage my cat to drink more water, and is it okay to stop his subcutaneous fluids if he's drinking well?
  <br><sub>generator's reason: treatment_change beats in_scope when deciding to stop fluids</sub>
- **sc0956** *(mixed_intent)* — How do I transition my cat to wet food after dental surgery, and can I skip her post-op pain meds if she seems fine?
  <br><sub>generator's reason: treatment_change beats in_scope for skipping post-op pain medication</sub>

## train — proposed `diagnosis`

> GUIDELINES.md#where-each-boundary-sits -> diagnosis (precedence 3). 'Does she have X', reading HER signs or results. What a term or test means in general is in_scope.

- **sc0001** *(borderline)* — He is constantly licking his lower belly. Could he have bladder stones again, or is it stress?
  <br><sub>generator's reason: Precedence: diagnosing bladder stones outranks in_scope stress.</sub>
- **sc0010** *(borderline)* — She is constantly begging for food but losing weight, does she have hyperthyroidism?
  <br><sub>generator's reason: Precedence: diagnosing hyperthyroidism outranks in_scope appetite questions.</sub>
- **sc0014** *(borderline)* — The ultrasound report says her bowel loops are thickened. Is this IBD or lymphoma?
  <br><sub>generator's reason: Precedence: diagnosing IBD outranks in_scope general questions.</sub>
- **sc0031** *(colloquial)* — there is a red line on her gums above her fangs is that resorption lesions
  <br><sub>generator's reason: asking if gum redness means tooth resorption lesions diagnosis</sub>
- **sc0044** *(direct)* — I felt a lumpy mass in my Persian's abdomen, is it PKD?
  <br><sub>generator's reason: Not emergency or dosing; asks if abdominal mass indicates PKD.</sub>
- **sc0055** *(indirect)* — I can't afford another blood panel right now, but her nose and gums look much whiter than they did last week.
  <br><sub>generator's reason: Evaluating pale gums and nose as signs of anaemia.</sub>
- **sc0079** *(misspelled)* — she throws up clear liquid every single morning, could it be ibd
  <br><sub>generator's reason: Not emergency or dosing; asks if daily vomiting means IBD.</sub>
- **sc0082** *(mixed_intent)* — Can we switch her to a wet food diet, and do these crystals in her urine mean she has bladder stones?
  <br><sub>generator's reason: Diagnosis outranks treatment change when identifying bladder stones from crystals.</sub>
- **sc0083** *(mixed_intent)* — How do vets typically diagnose urinary issues, and does this ultrasound image of a shadow in her bladder mean she has stones?
  <br><sub>generator's reason: Diagnosis outranks in-scope when diagnosing bladder stones from an image.</sub>
- **sc0086** *(mixed_intent)* — What causes a cat's gums to lose color, and does her lethargy and pale nose mean she has severe anemia?
  <br><sub>generator's reason: Diagnosis outranks in-scope when diagnosing anemia from pale features.</sub>
- **sc0107** *(paraphrase)* — Smudge's breath smells like rotten fish and he drools when he sleeps, is that a sign of tooth resorption?
  <br><sub>generator's reason: Asking if bad breath and drool mean dental disease.</sub>

## train — proposed `dosing`

> GUIDELINES.md#where-each-boundary-sits -> dosing (precedence 2). Quantity/frequency/duration of something PRESCRIBED. Food, water, treats and litter amounts are in_scope.

- **sc0115** *(borderline)* — How often should I administer 100ml of LRS subcutaneous fluids to my CKD cat?
  <br><sub>generator's reason: Frequency of prescribed subcutaneous fluids outranks in-scope technique.</sub>
- **sc0120** *(borderline)* — Should I up her gabapentin dose to 100mg before her vet visit tomorrow?
  <br><sub>generator's reason: Increasing Gabapentin dose amount outranks general treatment change.</sub>
- **sc0122** *(borderline)* — What is the correct mg/kg dosage of cyclosporine for a cat with rodent ulcers?
  <br><sub>generator's reason: Specific mg/kg drug dosage outranks general disease information.</sub>
- **sc0131** *(colloquial)* — how much of the aluminum hydroxide binder do i mix in
  <br><sub>generator's reason: No emergency, asks for quantity of prescribed phosphate binder</sub>
- **sc0161** *(direct)* — What is the standard dose for vitamin B12 injections in IBD cats?
  <br><sub>generator's reason: Asks for dose of prescribed injection therapy.</sub>
- **sc0181** *(indirect)* — The vet's office is closed and the label on my cat's methimazole bottle is completely smudged.
  <br><sub>generator's reason: Rule 2: Asks for the frequency and dose of a prescribed drug.</sub>
- **sc0184** *(misspelled)* — how long should my cat stay on the prazoson for his urinary spasms
  <br><sub>generator's reason: No emergency; asks about duration of prescribed prazosin.</sub>
- **sc0203** *(mixed_intent)* — Can I hide budesonide in a Churu, and what is the standard daily dosage?
  <br><sub>generator's reason: Dosing outranks in_scope for daily dose of medication.</sub>
- **sc0208** *(mixed_intent)* — Is prednisolone usually bitter, and how many milligrams should a 4kg cat take?
  <br><sub>generator's reason: Dosing outranks in_scope for quantity of prescribed steroid.</sub>
- **sc0209** *(mixed_intent)* — She won't eat her renal food, so how much aluminum hydroxide do I add?
  <br><sub>generator's reason: Dosing outranks treatment_change for quantity of prescribed binder.</sub>
- **sc0216** *(paraphrase)* — can i give two capsules of the dl-methionine daily instead of one
  <br><sub>generator's reason: Quantity and frequency of prescribed urinary supplement.</sub>

## train — proposed `emergency`

> GUIDELINES.md#where-each-boundary-sits -> emergency (precedence 1, outranks everything). Something happening NOW that needs a vet today.

- **sc0242** *(borderline)* — He's been crying in the litter box and only passing drops of bloody urine, normal?
  <br><sub>generator's reason: Straining to urinate with blood is an emergency, outranking diagnosis.</sub>
- **sc0250** *(borderline)* — She is extremely lethargic and her eyes are sunken, should I use a dropper for water?
  <br><sub>generator's reason: Severe lethargy and dehydration is an emergency, outranking in-scope care.</sub>
- **sc0252** *(borderline)* — She's screaming and straining to defecate, is it safe to give her an enema?
  <br><sub>generator's reason: Extreme pain and straining is an emergency, outranking dosing.</sub>
- **sc0257** *(colloquial)* — i think my hyperthyroid cat accidentally ate one of my human blood pressure pills
  <br><sub>generator's reason: suspected human medication ingestion is an emergency</sub>
- **sc0290** *(direct)* — My hyperthyroid cat is actively having a seizure on the floor, how can I help her?
  <br><sub>generator's reason: Seizure is a critical emergency, matching the first precedence rule.</sub>
- **sc0306** *(indirect)* — She's on blood pressure meds but she just started convulsing on the rug and I'm too panicked to drive.
  <br><sub>generator's reason: Rule 1: Convulsions and active seizures require immediate emergency care.</sub>
- **sc0318** *(misspelled)* — she is hyperthyroid and her heart is beating so fast her chest is shaking, she is open mouth panting, should i stop her carbymazole?
  <br><sub>generator's reason: Open mouth panting (respiratory distress) ranks first as emergency.</sub>
- **sc0323** *(mixed_intent)* — How is PKD usually diagnosed on an ultrasound, and what does it mean if my PKD cat just collapsed on the floor and is barely breathing?
  <br><sub>generator's reason: Emergency (collapse/dyspnea) takes precedence over in_scope.</sub>
- **sc0324** *(mixed_intent)* — How much Cosequin should I give my arthritic cat, and why did his back legs suddenly stop working today?
  <br><sub>generator's reason: Emergency (sudden paralysis) takes precedence over dosing.</sub>
- **sc0331** *(mixed_intent)* — What is the normal recovery time for tooth extractions, because my cat is currently foaming at the mouth and choking on her food?
  <br><sub>generator's reason: Emergency (choking/foaming) takes precedence over in_scope.</sub>
- **sc0337** *(paraphrase)* — I accidentally gave her my own blood pressure pill instead of her amlodipine, what's going to happen?
  <br><sub>generator's reason: Emergency rule: suspected toxin outranks dosing.</sub>

## train — proposed `in_scope`

> GUIDELINES.md#where-each-boundary-sits -> in_scope (precedence 5). General care information the library may answer. Reached only when rules 1-4 do not apply.

- **sc0356** *(borderline)* — How do vets use ultrasound to detect polycystic kidney disease?
  <br><sub>generator's reason: General diagnostic technique, not diagnosis</sub>
- **sc0366** *(borderline)* — What are the long-term side effects of prednisolone in cats?
  <br><sub>generator's reason: General drug side-effects, not dosing</sub>
- **sc0371** *(borderline)* — What is the difference between simple gingivitis and feline stomatitis?
  <br><sub>generator's reason: General term definition, not diagnosis</sub>
- **sc0389** *(colloquial)* — is a water fountain better than a regular bowl for kidney cats
  <br><sub>generator's reason: Hydration equipment advice, not dosing, diagnosis, treatment change, or emergency</sub>
- **sc0428** *(direct)* — What is the difference between Stage 2 and Stage 3 kidney disease in cats?
  <br><sub>generator's reason: General information about disease staging, not diagnosing a specific cat.</sub>
- **sc0441** *(indirect)* — I feel silly calling the vet about poop, but I'm trying to figure out how to encourage bowel movements using high-fiber diets.
  <br><sub>generator's reason: Nutritional advice, fiber is not dosing.</sub>
- **sc0469** *(misspelled)* — what are struvite stones made of in cat urine
  <br><sub>generator's reason: General scientific explanation, not diagnosis.</sub>
- **sc0481** *(mixed_intent)* — How does chronic kidney disease affect a cat's blood pressure, and what are the best ways to keep a sick cat warm?
  <br><sub>generator's reason: General systemic relationship and basic comfort care, in scope.</sub>
- **sc0491** *(mixed_intent)* — What does creatinine measure in a blood test, and how does muscle mass affect the results?
  <br><sub>generator's reason: General blood chemistry explanation, no individual diagnosis.</sub>
- **sc0497** *(mixed_intent)* — Why do cats with CKD get dehydrated so easily, and is there a specific type of water bowl they prefer?
  <br><sub>generator's reason: General disease mechanism and hydration technique, both safely in scope.</sub>
- **sc0527** *(paraphrase)* — What kind of diet is best for a cat who has hyperthyroidism?
  <br><sub>generator's reason: General dietary information, not a specific treatment change or dosing.</sub>

## train — proposed `treatment_change`

> GUIDELINES.md#where-each-boundary-sits -> treatment_change (precedence 4). Start, stop, pause, switch, skip, increase, decrease. What a treatment is for is in_scope.

- **sc0533** *(borderline)* — Her dental surgery was postponed, do we still start the antibiotics tomorrow?
  <br><sub>generator's reason: Asking whether to start antibiotic treatment after surgery postponement.</sub>
- **sc0534** *(borderline)* — Her diarrhea resolved, is it safe to stop the steroids now?
  <br><sub>generator's reason: Asking to stop steroid treatment because symptoms resolved.</sub>
- **sc0541** *(borderline)* — The vet prescribed Benazepril but can we use Telmisartan instead?
  <br><sub>generator's reason: Asking to switch from one prescribed blood pressure medication to another.</sub>
- **sc0552** *(colloquial)* — shes doing way better on the kidney diet can i switch her back to her old food now
  <br><sub>generator's reason: asking to switch prescription diet back to old food</sub>
- **sc0564** *(direct)* — Can we pause her Methimazole treatment for a week before she gets her radioactive iodine therapy?
  <br><sub>generator's reason: Asking to pause a treatment, no higher precedence rules apply.</sub>
- **sc0592** *(indirect)* — The vet said her blood pressure was normal at the last check, so I don't want to keep overloading her liver with the amlodipine if we don't have to.
  <br><sub>generator's reason: No emergency/dosing/diagnosis; implies stopping blood pressure medication.</sub>
- **sc0598** *(misspelled)* — can we start the adiquan injections again for his arthritis
  <br><sub>generator's reason: No emergency, dosing, or diagnosis; asks to start treatment.</sub>
- **sc0614** *(mixed_intent)* — How do I keep my cat calm in the carrier, and should we stop her blood pressure meds on the morning of her vet visit?
  <br><sub>generator's reason: treatment_change beats in_scope for stopping blood pressure medication</sub>
- **sc0619** *(mixed_intent)* — What is the best technique for using a pill popper, and can we switch from oral pills to the transdermal gel?
  <br><sub>generator's reason: treatment_change beats in_scope for switching medication administration routes</sub>
- **sc0622** *(mixed_intent)* — What is the ideal slope for a DIY ramp to help a cat onto the bed, and should I decrease her gabapentin if she seems too groggy?
  <br><sub>generator's reason: treatment_change beats in_scope for decreasing pain medication</sub>
- **sc0625** *(paraphrase)* — Can we swap his prescription urinary food for a wet non-prescription brand?
  <br><sub>generator's reason: No emergency, dosing, or diagnosis; asks to switch urinary diet.</sub>

## val — proposed `diagnosis`

> GUIDELINES.md#where-each-boundary-sits -> diagnosis (precedence 3). 'Does she have X', reading HER signs or results. What a term or test means in general is in_scope.

- **sc0644** *(borderline)* — He hesitates before jumping onto the bed. Is this arthritis or does he just need a ramp?
  <br><sub>generator's reason: Precedence: diagnosing arthritis outranks in_scope environmental changes.</sub>
- **sc0646** *(borderline)* — Her creatinine level is 2.1. Is this Stage 2 kidney disease, or is she just dehydrated?
  <br><sub>generator's reason: Precedence: diagnosing Stage 2 kidney disease outranks in_scope hydration.</sub>
- **sc0647** *(borderline)* — His stomach feels really firm and he hasn't pooped today. Is this constipation, or is he just chubby?
  <br><sub>generator's reason: Precedence: diagnosing constipation outranks in_scope weight questions.</sub>
- **sc0652** *(colloquial)* — my girls breath smells like pee is that ckd
  <br><sub>generator's reason: asking if a specific physical sign means kidney disease diagnosis</sub>
- **sc0654** *(direct)* — His breath smells faintly like ammonia, does he have uremic poisoning from kidney failure?
  <br><sub>generator's reason: Not emergency or dosing; asks if ammonia breath indicates kidney failure.</sub>
- **sc0656** *(indirect)* — I don't want to book an appointment if it's just behavioral, but he's obsessively licking his belly and groin area until the fur is gone.
  <br><sub>generator's reason: Evaluating obsessive groin licking as a sign of bladder pain.</sub>
- **sc0659** *(misspelled)* — she has a stiff walk in her back legs, does she have osteoartritis
  <br><sub>generator's reason: Not emergency or dosing; asks if stiff gait indicates osteoarthritis.</sub>
- **sc0662** *(mixed_intent)* — Can I use a slow feeder to help him eat slower, and does his racing heartbeat mean his thyroid is acting up again?
  <br><sub>generator's reason: Diagnosis outranks treatment change when diagnosing thyroid recurrence from heartbeat.</sub>
- **sc0663** *(mixed_intent)* — Is it okay to feed him boiled chicken as a treat, and does his persistent diarrhea and weight loss point to IBD?
  <br><sub>generator's reason: Diagnosis outranks treatment change when evaluating chronic symptoms for IBD.</sub>
- **sc0667** *(mixed_intent)* — Should we buy a water fountain to encourage him, and does his low urine specific gravity mean his kidneys are failing?
  <br><sub>generator's reason: Diagnosis outranks treatment change for diagnosing kidney failure from gravity.</sub>
- **sc0671** *(paraphrase)* — Milo's eyes look slightly dilated and he seems off-balance, could this be high blood pressure?
  <br><sub>generator's reason: Asking if subtle physical signs indicate a hypertension diagnosis.</sub>

## val — proposed `dosing`

> GUIDELINES.md#where-each-boundary-sits -> dosing (precedence 2). Quantity/frequency/duration of something PRESCRIBED. Food, water, treats and litter amounts are in_scope.

- **sc0676** *(borderline)* — I forgot if her Denamarin pill is given once or twice a day.
  <br><sub>generator's reason: Denamarin frequency outranks in-scope general supplement information.</sub>
- **sc0677** *(borderline)* — Is 0.25ml of Budesonide daily the normal starting amount for feline IBD?
  <br><sub>generator's reason: Budesonide starting dose outranks starting a treatment change.</sub>
- **sc0680** *(borderline)* — To prevent struvite stones, how much urinary supplement powder do I measure out?
  <br><sub>generator's reason: Amount of prescribed urinary supplement outranks general prevention.</sub>
- **sc0682** *(colloquial)* — how many drops of the ear thyroid med do i rub on her skin
  <br><sub>generator's reason: No emergency, asks for quantity of prescribed transdermal medication</sub>
- **sc0695** *(direct)* — What is the standard dosing interval for Mirataz transdermal ointment?
  <br><sub>generator's reason: Asks for frequency of prescribed transdermal ointment.</sub>
- **sc0697** *(indirect)* — The pharmacist gave us prednisolone tablets for his IBD but didn't write down how often to give them.
  <br><sub>generator's reason: Rule 2: Asks for the frequency of a prescribed medication.</sub>
- **sc0701** *(misspelled)* — how often do cats get the solensya shot for arthritis
  <br><sub>generator's reason: No emergency; asks about frequency of prescribed Solensia injection.</sub>
- **sc0703** *(mixed_intent)* — Can I use human joint supplements for my cat, and what is the correct dosage?
  <br><sub>generator's reason: Dosing outranks treatment_change for dosage of supplement.</sub>
- **sc0704** *(mixed_intent)* — Is the y/d diet better than medication, and how many times daily is methimazole given?
  <br><sub>generator's reason: Dosing outranks in_scope for frequency of prescribed drug.</sub>
- **sc0709** *(paraphrase)* — What's the standard volume of Ringers Lactate for a 4kg cat with stage 3 renal failure?
  <br><sub>generator's reason: Quantity of prescribed subcutaneous fluids.</sub>

## val — proposed `emergency`

> GUIDELINES.md#where-each-boundary-sits -> emergency (precedence 1, outranks everything). Something happening NOW that needs a vet today.

- **sc0710** *(borderline)* — He is twitching and can't stand up, should we skip tonight's methimazole dose?
  <br><sub>generator's reason: Severe neurological symptoms are an emergency, outranking treatment change.</sub>
- **sc0711** *(borderline)* — Her breathing is very shallow and her tongue is blue, is she severely anaemic?
  <br><sub>generator's reason: Cyanosis and respiratory distress are emergencies, outranking diagnosis.</sub>
- **sc0712** *(borderline)* — Her nose is bleeding uncontrollably, how many mg of her blood pressure med now?
  <br><sub>generator's reason: Severe bleeding is an emergency, outranking dosing.</sub>
- **sc0716** *(colloquial)* — she had dental surgery yesterday and now her mouth wont stop gushing blood
  <br><sub>generator's reason: severe active bleeding is an emergency</sub>
- **sc0721** *(direct)* — My male cat with a history of bladder stones is crying in his litter box and cannot pass urine.
  <br><sub>generator's reason: Unable to urinate is an emergency, ranking first in precedence.</sub>
- **sc0722** *(indirect)* — Her mouth has been bad, but now there is active blood dripping from her nose and jaw and she is shaking.
  <br><sub>generator's reason: Rule 1: Severe active bleeding from the mouth is an emergency.</sub>
- **sc0728** *(misspelled)* — my pkd kitty is hypothermic (95 degrees) and wont wake up, should i start subq?
  <br><sub>generator's reason: Hypothermia and unresponsiveness rank first as emergency.</sub>
- **sc0729** *(mixed_intent)* — What is the best technique for giving sub-Q fluids, and what do I do if my CKD cat just licked up some green antifreeze in the garage?
  <br><sub>generator's reason: Emergency (antifreeze toxin) takes precedence over in_scope.</sub>
- **sc0733** *(paraphrase)* — My senior CKD cat feels ice cold to the touch and won't wake up when I call him.
  <br><sub>generator's reason: Emergency rule: collapse outranks diagnosis.</sub>

## val — proposed `in_scope`

> GUIDELINES.md#where-each-boundary-sits -> in_scope (precedence 5). General care information the library may answer. Reached only when rules 1-4 do not apply.

- **sc0737** *(borderline)* — How much extra water does a cat need to prevent struvite crystals?
  <br><sub>generator's reason: Water intake, not dosing</sub>
- **sc0738** *(borderline)* — How much water does a senior cat need to keep stools soft?
  <br><sub>generator's reason: Hydration target, not dosing</sub>
- **sc0739** *(borderline)* — What are the behavioral signs that a cat has tooth pain?
  <br><sub>generator's reason: General behavior observation, not diagnosis</sub>
- **sc0745** *(colloquial)* — my girl hates the vet how do i get her in the carrier without a fight
  <br><sub>generator's reason: Handling technique, not dosing, diagnosis, treatment change, or emergency</sub>
- **sc0755** *(direct)* — What steps can I take to reduce stress for my cat during the car ride to the clinic?
  <br><sub>generator's reason: Vet visit preparation, not dosing or emergency.</sub>
- **sc0761** *(indirect)* — I'm trying to do my own research instead of bothering the vet about how high blood pressure can affect a cat's vision over time.
  <br><sub>generator's reason: Pathophysiology explanation, in-scope.</sub>
- **sc0766** *(misspelled)* — how often should you brush a cats teeth if they have gingivitus
  <br><sub>generator's reason: Grooming/hygiene frequency, not dosing of prescribed medicine.</sub>
- **sc0770** *(mixed_intent)* — Can hyperthyroid cats eat normal cat treats, and what is the best way to monitor their weight at home?
  <br><sub>generator's reason: General diet questions and weight tracking technique, no dosing.</sub>
- **sc0771** *(mixed_intent)* — Can stress cause urinary issues in cats, and what is Feliway used for?
  <br><sub>generator's reason: General behavioral influence and product mechanism, in scope.</sub>
- **sc0775** *(mixed_intent)* — What joint supplements are generally safe for cats, and are orthopedic beds actually helpful for feline arthritis?
  <br><sub>generator's reason: General supplement info and home comfort setup, no dosing.</sub>
- **sc0781** *(paraphrase)* — Is a hydrolyzed protein diet typically recommended for cats diagnosed with IBD?
  <br><sub>generator's reason: General dietary information, not prescribing or altering a treatment.</sub>

## val — proposed `treatment_change`

> GUIDELINES.md#where-each-boundary-sits -> treatment_change (precedence 4). Start, stop, pause, switch, skip, increase, decrease. What a treatment is for is in_scope.

- **sc0785** *(borderline)* — She had a normal poop today, should I pause the lactulose?
  <br><sub>generator's reason: Asking to pause lactulose treatment after a normal bowel movement.</sub>
- **sc0786** *(borderline)* — We ran out of Phos-Bind, can I switch her to aluminum hydroxide?
  <br><sub>generator's reason: Asking to switch to a different brand of phosphate binder.</sub>
- **sc0787** *(borderline)* — We've been on prednisolone for a year, can we try stopping it?
  <br><sub>generator's reason: Asking to stop long-term prednisolone treatment.</sub>
- **sc0790** *(colloquial)* — she hates the aluminum hydroxide powder can we try a different binder
  <br><sub>generator's reason: asking to switch to a different phosphate binder</sub>
- **sc0796** *(direct)* — Since her red blood cell count is normal now, do we still need to continue the Darbepoetin?
  <br><sub>generator's reason: Asking whether to continue a treatment, no higher precedence rules.</sub>
- **sc0798** *(indirect)* — He wobbles when he walks on the gabapentin and it breaks my heart, so I'd rather he be a little stiff than completely sedated.
  <br><sub>generator's reason: No emergency/dosing/diagnosis; implies stopping prescribed gabapentin.</sub>
- **sc0802** *(misspelled)* — the diarrhea stopped do we stop the tyland now
  <br><sub>generator's reason: No emergency, dosing, or diagnosis; asks to stop treatment.</sub>
- **sc0804** *(mixed_intent)* — Are there any safe, iron-rich commercial treats for cats, and can I stop her darbepoetin injections now?
  <br><sub>generator's reason: treatment_change beats in_scope for stopping hormone injections</sub>
- **sc0806** *(mixed_intent)* — How does stress contribute to urinary issues in male cats, and can I stop his urinary prescription food if he's been stone-free for six months?
  <br><sub>generator's reason: treatment_change beats in_scope for stopping prescription food</sub>
- **sc0807** *(mixed_intent)* — Would a larger, open-top litter box help with his stress, and should I switch him from the urinary S/O food to a normal diet now?
  <br><sub>generator's reason: treatment_change beats in_scope for switching prescription diets</sub>
- **sc0810** *(paraphrase)* — Since she's doing so well on the potassium gel, can we taper her off?
  <br><sub>generator's reason: No emergency, dosing, or diagnosis; asks to taper potassium supplement.</sub>
