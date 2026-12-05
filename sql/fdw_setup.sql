CREATE EXTENSION IF NOT EXISTS postgres_fdw;

CREATE SCHEMA remote;

CREATE SERVER srv_lhe FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host 'localhost', port '5434', dbname 'hospital', connect_timeout '2');

CREATE USER MAPPING FOR CURRENT_USER SERVER srv_lhe OPTIONS (user 'postgres', password 'postgres');

IMPORT FOREIGN SCHEMA public LIMIT TO (patient_lhe, appointment_lhe) FROM SERVER srv_lhe INTO remote;

CREATE SERVER srv_isb FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host 'localhost', port '5435', dbname 'hospital', connect_timeout '2');

CREATE USER MAPPING FOR CURRENT_USER SERVER srv_isb OPTIONS (user 'postgres', password 'postgres');

IMPORT FOREIGN SCHEMA public LIMIT TO (patient_isb, appointment_isb) FROM SERVER srv_isb INTO remote;

CREATE VIEW patient_all AS
        SELECT * FROM patient_khi
        UNION ALL SELECT * FROM remote.patient_lhe
        UNION ALL SELECT * FROM remote.patient_isb;

CREATE VIEW appointment_all AS
        SELECT * FROM appointment_khi
        UNION ALL SELECT * FROM remote.appointment_lhe
        UNION ALL SELECT * FROM remote.appointment_isb;

CREATE VIEW patient_global AS
        SELECT p.*, b.insurance_provider, b.policy_number
        FROM patient_all p JOIN patient_billing b USING (patient_id);
