# Retrieval examples

Generated 2026-10-21T01:50:55+00:00 - collection `care_kb` (157 chunks), KB snapshot `kb-db1ee2a637b0`, embeddings: all-MiniLM-L6-v2 (onnx, chromadb DefaultEmbeddingFunction). Pipeline: dense top-20 + BM25 top-20 -> RRF (k=60) -> reranker: cross-encoder/ms-marco-MiniLM-L6-v2 (onnx); top-3 shown.
Columns: `cos` = cosine similarity (the answer step needs >= 0.35), `vec`/`bm25` = rank in each retriever (- = not in its top 20), `rerank` = cross-encoder score.


## Query
> How can I get my cat with kidney disease to drink more water?

### Retrieved context

1. **How to encourage your cat to drink** - International Cat Care - section *Which cats may benefit from drinking more*  
   cos 0.757 · vec 1 · bm25 2 · rerank 5.92  
   `icatcare_hydration::000` - https://icatcare.org/articles/how-to-encourage-your-cat-to-drink  
   > How to encourage your cat to drink - Which cats may benefit from drinking more Extra water intake can help cats with kidney disease, feline idiopathic cystitis, urinary stones or diabetes, and cats taking NSAIDs or certain other medications.

2. **Bladder and Kidney Stones** - Cornell Feline Health Center, Cornell University College of Veterinary Medicine - section *Prevention*  
   cos 0.696 · vec 6 · bm25 11 · rerank 3.148  
   `cornell_kidney_stones::005` - https://www.vet.cornell.edu/node/4057  
   > Bladder and Kidney Stones - Prevention - Ensure constant access to fresh water and encourage drinking. Cats prefer fresh water, so it should be replaced regularly. - Feed at least 50 percent wet food. - Encourage regular exercise. - Keep the litter box clean to encourage more frequent urination.

3. **Chronic kidney disease (CKD) in cats** - International Cat Care - section *Treatment*  
   cos 0.747 · vec 2 · bm25 20 · rerank 2.112  
   `icatcare_ckd::004` - https://icatcare.org/articles/chronic-kidney-disease-ckd-in-cats  
   > Chronic kidney disease (CKD) in cats - Treatment Treatment aims to manage symptoms, prevent complications and support the remaining kidney function. - **Diet:** Wet food is preferred over dry. Phosphate should be reduced and protein moderately reduced, usually by feeding a veterinary therapeutic kidney diet. - **Hydration:** Offer fresh water sources, flavoured water and water fountains. Some cats...


## Query
> What are the signs that chronic kidney disease is getting worse in a cat?

### Retrieved context

1. **Chronic kidney disease (CKD) in cats** - International Cat Care - section *Signs*  
   cos 0.827 · vec 2 · bm25 2 · rerank 9.04  
   `icatcare_ckd::001` - https://icatcare.org/articles/chronic-kidney-disease-ckd-in-cats  
   > Chronic kidney disease (CKD) in cats - Signs The most common signs are weight loss, reduced appetite, tiredness, and increased thirst and urination. Other signs include poor coat condition, high blood pressure, vomiting and bad breath.

2. **Chronic Kidney Disease in Cats** - VCA Animal Hospitals (content by LifeLearn Animal Health) - section *Clinical signs*  
   cos 0.838 · vec 1 · bm25 3 · rerank 8.196  
   `vca_ckd::002` - https://vcahospitals.com/know-your-pet/kidney-failure-chronic-in-cats  
   > Chronic Kidney Disease in Cats - Clinical signs - **Early signs** are often mistaken for normal aging: weight loss, poor coat, changes in appetite, and increased drinking and urination. - **Advanced signs** include poor appetite, lethargy, depression, vomiting, diarrhea, anemia, and bad breath, sometimes with mouth ulcers.

3. **Chronic Kidney Disease** - Cornell Feline Health Center, Cornell University College of Veterinary Medicine - section *Clinical Signs*  
   cos 0.768 · vec 3 · bm25 7 · rerank 7.101  
   `cornell_ckd::001` - https://www.vet.cornell.edu/node/4058  
   > Chronic Kidney Disease - Clinical Signs Early CKD often causes no visible symptoms. As the disease advances, cats may drink and urinate more, lose appetite, lose weight, and appear lethargic and unkempt. CKD also raises the risk of high blood pressure and anemia, which can affect vision, neurologic function, the heart, and energy levels.


## Query
> How do I give subcutaneous fluids to my cat at home?

### Retrieved context

1. **Subcutaneous Fluid Administration in Cats: Bag Method** - VCA Animal Hospitals (content by LifeLearn Animal Health) - section *Giving the fluids*  
   cos 0.744 · vec 4 · bm25 5 · rerank 8.435  
   `vca_subq_fluids::003` - https://vcahospitals.com/know-your-pet/subcutaneous-fluid-administration-in-cats  
   > Subcutaneous Fluid Administration in Cats: Bag Method - Giving the fluids 1. Lift ("tent") a fold of loose skin over the shoulder blades or the hips. 2. Slide the needle in horizontally under the skin. 3. Let go of the skin and open the line so the prescribed volume runs in. 4. If the volume is split between two sites, divide it evenly.

2. **Subcutaneous Fluid Administration in Cats: Bag Method** - VCA Animal Hospitals (content by LifeLearn Animal Health) - section *Setting up*  
   cos 0.759 · vec 2 · bm25 15 · rerank 6.392  
   `vca_subq_fluids::002` - https://vcahospitals.com/know-your-pet/subcutaneous-fluid-administration-in-cats  
   > Subcutaneous Fluid Administration in Cats: Bag Method - Setting up Prime the tubing, hang the bag about one meter (roughly 3 feet) above the cat's head, and attach a new sterile needle.

3. **Subcutaneous Fluid Administration in Cats: Bag Method** - VCA Animal Hospitals (content by LifeLearn Animal Health) - section *Practical tips*  
   cos 0.765 · vec 1 · bm25 7 · rerank 5.812  
   `vca_subq_fluids::005` - https://vcahospitals.com/know-your-pet/subcutaneous-fluid-administration-in-cats  
   > Subcutaneous Fluid Administration in Cats: Bag Method - Practical tips - Cleaning the skin with alcohol is usually unnecessary. - Warm the fluids to roughly body temperature. - A lump under the skin afterward is normal and is absorbed over a few hours. - A few air bubbles in the line are harmless. - Treats or gentle petting can help distract the cat. - Practising the routine without a needle can h...
