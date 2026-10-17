-- Seeded support groups and persona messages (fictional)
INSERT INTO groups (group_id, name, description, species, tags) VALUES
 ('g_ckd_cats',   'Cat Kidney Care',           'Owners managing feline CKD: diets, fluids, vet visits.', 'cat', ARRAY['ckd','kidney','senior','subq_fluids','renal_diet']),
 ('g_senior_cats','Senior Cat Care',           'Living well with cats over 10.',                         'cat', ARRAY['senior','arthritis','weight','ckd']),
 ('g_subq',       'Sub-Q Fluids at Home',      'Tips and moral support for giving fluids at home.',      'cat', ARRAY['subq_fluids','ckd','medication']),
 ('g_picky',      'Picky Eaters & Diet Switch','Getting cats to accept prescription diets.',            'cat', ARRAY['renal_diet','appetite','nutrition']),
 ('g_hyperT',     'Hyperthyroid Cats',         'Owners of cats with hyperthyroidism.',                  'cat', ARRAY['hyperthyroidism','senior']),
 ('g_diabetic',   'Diabetic Cats',             'Insulin, glucose curves and diet.',                     'cat', ARRAY['diabetes','insulin']),
 ('g_caregivers', 'Caregiver Support',         'For anyone caring for a chronically ill pet.',          NULL,  ARRAY['caregiver','support','end_of_life']),
 ('g_dog_kidney', 'Dog Kidney Disease',        'Owners of dogs with kidney disease.',                   'dog', ARRAY['ckd','kidney']);

INSERT INTO group_members (group_id, member_name) VALUES
 ('g_ckd_cats','Alex'),('g_ckd_cats','Sam'),('g_ckd_cats','Jordan'),
 ('g_subq','Sam'),('g_subq','Priya'),('g_picky','Jordan'),('g_senior_cats','Lee'),('g_caregivers','Morgan');

INSERT INTO group_messages (group_id, author, body, created_at) VALUES
 ('g_ckd_cats','Alex','How do you all keep track of water intake? I started marking the bowl.', now() - interval '2 day'),
 ('g_ckd_cats','Sam','Warming the fluids bag in a bowl of warm water made a big difference for us.', now() - interval '1 day'),
 ('g_subq','Priya','Week 3 of fluids. Treats right after helps a lot.', now() - interval '3 day'),
 ('g_picky','Jordan','Mixing 25% new food for a week, then 50% worked for my cat.', now() - interval '4 day');
