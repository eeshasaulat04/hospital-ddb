CREATE PUBLICATION pub_catalog FOR TABLE branch, doctor;

CREATE PUBLICATION pub_khi_fragments FOR TABLE patient_khi, appointment_khi;

CREATE PUBLICATION pub_lhe_fragments FOR TABLE patient_lhe, appointment_lhe;

CREATE PUBLICATION pub_isb_fragments FOR TABLE patient_isb, appointment_isb;

CREATE SUBSCRIPTION sub_catalog_lhe CONNECTION 'host=localhost port=5433 dbname=hospital user=postgres password=postgres' PUBLICATION pub_catalog;

CREATE SUBSCRIPTION sub_catalog_isb CONNECTION 'host=localhost port=5433 dbname=hospital user=postgres password=postgres' PUBLICATION pub_catalog;

CREATE SUBSCRIPTION sub_backup_khi_at_lhe CONNECTION 'host=localhost port=5433 dbname=hospital user=postgres password=postgres' PUBLICATION pub_khi_fragments;

CREATE SUBSCRIPTION sub_backup_lhe_at_isb CONNECTION 'host=localhost port=5434 dbname=hospital user=postgres password=postgres' PUBLICATION pub_lhe_fragments;

CREATE SUBSCRIPTION sub_backup_isb_at_khi CONNECTION 'host=localhost port=5435 dbname=hospital user=postgres password=postgres' PUBLICATION pub_isb_fragments;
