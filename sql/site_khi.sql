-- ===== Site 1 - Karachi (Head Office) =====

CREATE TABLE IF NOT EXISTS branch (
    branch_id    INT PRIMARY KEY,
    branch_name  VARCHAR(80) NOT NULL,
    city         VARCHAR(30) NOT NULL
);
CREATE TABLE IF NOT EXISTS doctor (
    doctor_id      INT PRIMARY KEY,
    full_name      VARCHAR(80) NOT NULL,
    specialization VARCHAR(40) NOT NULL,
    branch_id      INT NOT NULL REFERENCES branch(branch_id)
);


-- PRIMARY fragments for Karachi
CREATE TABLE IF NOT EXISTS patient_khi (
    patient_id    INT PRIMARY KEY,
    full_name     VARCHAR(80) NOT NULL,
    gender        CHAR(1) NOT NULL CHECK (gender IN ('M','F')),
    date_of_birth DATE NOT NULL,
    blood_group   VARCHAR(3),
    phone         VARCHAR(15),
    city          VARCHAR(30) NOT NULL CHECK (city = 'Karachi')
);
CREATE TABLE IF NOT EXISTS appointment_khi (
    appointment_id   INT PRIMARY KEY,
    patient_id       INT NOT NULL REFERENCES patient_khi(patient_id) ON DELETE CASCADE,
    doctor_id        INT NOT NULL REFERENCES doctor(doctor_id),
    appointment_date DATE NOT NULL,
    status           VARCHAR(12) NOT NULL CHECK (status IN ('Booked','Completed','Cancelled')),
    fee              NUMERIC(8,2) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_appointment_khi_patient ON appointment_khi(patient_id);


-- BACKUP fragments for Islamabad
CREATE TABLE IF NOT EXISTS patient_isb (
    patient_id    INT PRIMARY KEY,
    full_name     VARCHAR(80) NOT NULL,
    gender        CHAR(1) NOT NULL CHECK (gender IN ('M','F')),
    date_of_birth DATE NOT NULL,
    blood_group   VARCHAR(3),
    phone         VARCHAR(15),
    city          VARCHAR(30) NOT NULL 
);
CREATE TABLE IF NOT EXISTS appointment_isb (
    appointment_id   INT PRIMARY KEY,
    patient_id       INT NOT NULL ,
    doctor_id        INT NOT NULL ,
    appointment_date DATE NOT NULL,
    status           VARCHAR(12) NOT NULL CHECK (status IN ('Booked','Completed','Cancelled')),
    fee              NUMERIC(8,2) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_appointment_isb_patient ON appointment_isb(patient_id);


CREATE TABLE IF NOT EXISTS patient_billing (
    patient_id         INT PRIMARY KEY,
    insurance_provider VARCHAR(40),
    policy_number      VARCHAR(20)
);
