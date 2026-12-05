
-- Global (un-distributed) schema in 3NF, before fragmentation
CREATE TABLE branch (
    branch_id    INT PRIMARY KEY,
    branch_name  VARCHAR(80) NOT NULL,
    city         VARCHAR(30) NOT NULL
);
CREATE TABLE doctor (
    doctor_id      INT PRIMARY KEY,
    full_name      VARCHAR(80) NOT NULL,
    specialization VARCHAR(40) NOT NULL,
    branch_id      INT NOT NULL REFERENCES branch(branch_id)
);
CREATE TABLE patient (
    patient_id         INT PRIMARY KEY,
    full_name          VARCHAR(80) NOT NULL,
    gender             CHAR(1) NOT NULL,
    date_of_birth      DATE NOT NULL,
    blood_group        VARCHAR(3),
    phone              VARCHAR(15),
    city               VARCHAR(30) NOT NULL,
    insurance_provider VARCHAR(40),
    policy_number      VARCHAR(20)
);
CREATE TABLE appointment (
    appointment_id   INT PRIMARY KEY,
    patient_id       INT NOT NULL REFERENCES patient(patient_id),
    doctor_id        INT NOT NULL REFERENCES doctor(doctor_id),
    appointment_date DATE NOT NULL,
    status           VARCHAR(12) NOT NULL,
    fee              NUMERIC(8,2) NOT NULL
);
