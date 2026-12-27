-- ============================================================================
-- SOLARGRID Reference Database Schema Export (solar_microgrid_db)
-- NOTE: Reference documentation only. The Flask application connects directly
-- to the existing MySQL database and NEVER executes this script on startup.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS `solar_microgrid_db`;
USE `solar_microgrid_db`;

-- 1. HOUSEHOLD
CREATE TABLE `household` (
  `HouseID` int NOT NULL AUTO_INCREMENT,
  `OwnerName` varchar(100) NOT NULL,
  `Address` varchar(200) NOT NULL,
  `Role` varchar(20) NOT NULL,
  PRIMARY KEY (`HouseID`),
  CONSTRAINT `household_chk_1` CHECK (`Role` IN ('PROSUMER', 'CONSUMER', 'BOTH'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 2. MICROGRID_METER (1:1 with HOUSEHOLD)
CREATE TABLE `microgrid_meter` (
  `MeterID` int NOT NULL AUTO_INCREMENT,
  `HouseID` int DEFAULT NULL,
  `MeterNumber` varchar(30) NOT NULL,
  `InstallationDate` date NOT NULL,
  `MeterStatus` varchar(20) DEFAULT 'ACTIVE',
  PRIMARY KEY (`MeterID`),
  UNIQUE KEY `MeterNumber` (`MeterNumber`),
  UNIQUE KEY `UQ_METER_HOUSEHOLD` (`HouseID`),
  CONSTRAINT `FK_METER_HOUSEHOLD` FOREIGN KEY (`HouseID`) REFERENCES `household` (`HouseID`) ON DELETE CASCADE,
  CONSTRAINT `microgrid_meter_chk_1` CHECK (`MeterStatus` IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 3. ENERGY_GENERATION
CREATE TABLE `energy_generation` (
  `GenerationID` int NOT NULL AUTO_INCREMENT,
  `MeterID` int DEFAULT NULL,
  `GenerationDate` date NOT NULL,
  `UnitsGenerated` decimal(10,2) NOT NULL,
  PRIMARY KEY (`GenerationID`),
  KEY `FK_GENERATION_METER` (`MeterID`),
  CONSTRAINT `FK_GENERATION_METER` FOREIGN KEY (`MeterID`) REFERENCES `microgrid_meter` (`MeterID`) ON DELETE CASCADE,
  CONSTRAINT `energy_generation_chk_1` CHECK (`UnitsGenerated` >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 4. ENERGY_CONSUMPTION
CREATE TABLE `energy_consumption` (
  `ConsumptionID` int NOT NULL AUTO_INCREMENT,
  `MeterID` int DEFAULT NULL,
  `ConsumptionDate` date NOT NULL,
  `UnitsConsumed` decimal(10,2) NOT NULL,
  PRIMARY KEY (`ConsumptionID`),
  KEY `FK_CONSUMPTION_METER` (`MeterID`),
  CONSTRAINT `FK_CONSUMPTION_METER` FOREIGN KEY (`MeterID`) REFERENCES `microgrid_meter` (`MeterID`) ON DELETE CASCADE,
  CONSTRAINT `energy_consumption_chk_1` CHECK (`UnitsConsumed` >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 5. P2P_CONTRACT
CREATE TABLE `p2p_contract` (
  `ContractID` int NOT NULL AUTO_INCREMENT,
  `SellerHouseID` int DEFAULT NULL,
  `BuyerHouseID` int DEFAULT NULL,
  `ContractDate` date NOT NULL,
  `UnitsAgreed` decimal(10,2) NOT NULL,
  `PricePerUnit` decimal(10,2) NOT NULL,
  `ContractStatus` varchar(20) DEFAULT 'ACTIVE',
  PRIMARY KEY (`ContractID`),
  KEY `FK_CONTRACT_SELLER` (`SellerHouseID`),
  KEY `FK_CONTRACT_BUYER` (`BuyerHouseID`),
  CONSTRAINT `FK_CONTRACT_BUYER` FOREIGN KEY (`BuyerHouseID`) REFERENCES `household` (`HouseID`) ON DELETE RESTRICT,
  CONSTRAINT `FK_CONTRACT_SELLER` FOREIGN KEY (`SellerHouseID`) REFERENCES `household` (`HouseID`) ON DELETE RESTRICT,
  CONSTRAINT `CHK_DIFFERENT_HOUSES` CHECK (`SellerHouseID` <> `BuyerHouseID`),
  CONSTRAINT `p2p_contract_chk_1` CHECK (`UnitsAgreed` > 0),
  CONSTRAINT `p2p_contract_chk_2` CHECK (`PricePerUnit` > 0),
  CONSTRAINT `p2p_contract_chk_3` CHECK (`ContractStatus` IN ('ACTIVE', 'COMPLETED', 'CANCELLED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 6. MONTHLY_SETTLEMENT
CREATE TABLE `monthly_settlement` (
  `SettlementID` int NOT NULL AUTO_INCREMENT,
  `ContractID` int DEFAULT NULL,
  `SettlementMonth` varchar(20) NOT NULL,
  `UnitsTransferred` decimal(10,2) NOT NULL,
  `SettlementStatus` varchar(20) DEFAULT 'PENDING',
  PRIMARY KEY (`SettlementID`),
  KEY `FK_SETTLEMENT_CONTRACT` (`ContractID`),
  CONSTRAINT `FK_SETTLEMENT_CONTRACT` FOREIGN KEY (`ContractID`) REFERENCES `p2p_contract` (`ContractID`) ON DELETE CASCADE,
  CONSTRAINT `monthly_settlement_chk_1` CHECK (`UnitsTransferred` >= 0),
  CONSTRAINT `monthly_settlement_chk_2` CHECK (`SettlementStatus` IN ('PENDING', 'PAID', 'FAILED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 7. USER_ACCOUNT
CREATE TABLE `user_account` (
  `UserID` int NOT NULL AUTO_INCREMENT,
  `HouseID` int DEFAULT NULL,
  `Name` varchar(100) NOT NULL,
  `Email` varchar(150) NOT NULL,
  `PasswordHash` varchar(255) NOT NULL,
  `UserRole` varchar(20) NOT NULL,
  `AccountStatus` varchar(20) DEFAULT 'ACTIVE',
  `CreatedAt` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`UserID`),
  UNIQUE KEY `Email` (`Email`),
  KEY `FK_USER_HOUSEHOLD` (`HouseID`),
  CONSTRAINT `FK_USER_HOUSEHOLD` FOREIGN KEY (`HouseID`) REFERENCES `household` (`HouseID`) ON DELETE RESTRICT,
  CONSTRAINT `CHK_ACCOUNT_STATUS` CHECK (`AccountStatus` IN ('ACTIVE', 'INACTIVE')),
  CONSTRAINT `CHK_USER_ROLE` CHECK (`UserRole` IN ('ADMIN', 'PROSUMER', 'CONSUMER'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ============================================================================
-- TRIGGERS
-- ============================================================================

DELIMITER $$

CREATE TRIGGER `CHECK_SELLER`
BEFORE INSERT ON `p2p_contract`
FOR EACH ROW
BEGIN
    DECLARE v_valid INT;

    SELECT COUNT(*) INTO v_valid
    FROM HOUSEHOLD H
    JOIN MICROGRID_METER M
      ON H.HouseID = M.HouseID
    WHERE H.HouseID = NEW.SellerHouseID
      AND H.Role IN ('PROSUMER', 'BOTH')
      AND M.MeterStatus = 'ACTIVE';

    IF v_valid = 0 THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Seller must be a prosumer with an active meter';
    END IF;
END$$

CREATE TRIGGER `TRG_USER_ACCOUNT_BI`
BEFORE INSERT ON `user_account`
FOR EACH ROW
BEGIN
    IF UPPER(NEW.UserRole) = 'ADMIN' AND NEW.HouseID IS NOT NULL THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'ADMIN accounts must have HouseID set to NULL';
    END IF;
    IF UPPER(NEW.UserRole) IN ('PROSUMER', 'CONSUMER') AND NEW.HouseID IS NULL THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'PROSUMER and CONSUMER accounts must have a valid HouseID';
    END IF;
END$$

CREATE TRIGGER `TRG_USER_ACCOUNT_BU`
BEFORE UPDATE ON `user_account`
FOR EACH ROW
BEGIN
    IF UPPER(NEW.UserRole) = 'ADMIN' AND NEW.HouseID IS NOT NULL THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'ADMIN accounts must have HouseID set to NULL';
    END IF;
    IF UPPER(NEW.UserRole) IN ('PROSUMER', 'CONSUMER') AND NEW.HouseID IS NULL THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'PROSUMER and CONSUMER accounts must have a valid HouseID';
    END IF;
END$$

DELIMITER ;
