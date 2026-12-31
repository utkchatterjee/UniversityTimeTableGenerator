# University Timetable Generator

**An automated, constraint-based university master timetable generation system**

A collaborative project to automate the generation of university master timetables by considering course offerings, student demand, room availability, scheduling constraints, and academic requirements.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Problem Statement](#2-problem-statement)
3. [Project Objectives](#3-project-objectives)
4. [How the System Works](#4-how-the-system-works)
5. [Technology Stack](#5-technology-stack)
6. [Repository Structure](#6-repository-structure)
7. [Input Data and Dataset Description](#7-input-data-and-dataset-description)
8. [How to Prepare Input Data](#8-how-to-prepare-input-data)
9. [Installation and Local Setup](#9-installation-and-local-setup)
10. [Running the Application](#10-running-the-application)
11. [Understanding the Generated Output](#11-understanding-the-generated-output)
12. [Validation and Review Flags](#12-validation-and-review-flags)
13. [Team Collaboration and Contribution](#13-team-collaboration-and-contribution)
14. [Current Limitations and Future Improvements](#14-current-limitations-and-future-improvements)

---

# 1. Project Overview

University Timetable Generator is a software system designed to generate conflict-aware master timetables for a university.

Preparing a university timetable is a complex scheduling problem. Multiple academic programmes, departments, semesters, courses, instructors, classrooms, laboratories, and student groups must be accommodated within a limited number of available time slots.

The system aims to automate this process using constraint-based optimization.

The project combines:

- Course and curriculum data processing.
- Student-demand and academic-history data.
- Conflict detection.
- Constraint-based timetable optimization using Google OR-Tools CP-SAT.
- Classroom allocation and capacity checking.
- Generation of multiple timetable alternatives.
- Timetable validation and review reporting.
- A browser-based interface for exploring generated schedules.

The repository contains the Python timetable-generation application under `src/`, its supporting datasets under `files/`, and the pre-existing `Backend/` component.

# 2. Problem Statement

Manual university timetable preparation becomes increasingly difficult as the number of courses, departments, students, and academic programmes grows.

A timetable must satisfy several requirements simultaneously:

### 2.1 Course Scheduling

Every offered course must be assigned an appropriate lecture, tutorial, or laboratory time slot.

### 2.2 Student Conflicts

Students may register for courses across different semesters or disciplines. Courses with overlapping student demand should not be scheduled simultaneously when that would create a conflict.

Backlog and repeat-course demand can also affect the scheduling requirements.

### 2.3 Room Allocation

Each scheduled session must be assigned a suitable classroom or laboratory.

Room allocation must consider:

- Room capacity.
- Session requirements.
- Room availability.
- Compatibility between the session and the assigned venue.

### 2.4 Faculty and Offering Constraints

Course offerings, instructors, and their associated scheduling information must be considered while constructing the timetable.

### 2.5 Multiple Valid Timetable Alternatives

There may be several feasible schedules. Generating alternatives allows administrators to compare different arrangements rather than relying on a single solution.

The goal of this project is to automate these decisions while minimizing scheduling conflicts and producing usable timetable alternatives.

# 3. Project Objectives

The main objectives are:

1. Automate the generation of university master timetables.
2. Process structured course, offering, room, and academic-history datasets.
3. Identify potential conflicts between courses.
4. Use constraint programming to search for feasible schedules.
5. Allocate rooms while considering capacity requirements.
6. Generate multiple timetable alternatives.
7. Validate generated schedules independently.
8. Provide a browser-based interface for timetable exploration.
9. Make the system modular so that additional departments, programmes, courses, and constraints can be incorporated.

# 4. How the System Works

The application follows a modular scheduling pipeline.

## 4.1 Data Loading and Preprocessing

The input datasets are loaded and converted into structured representations required by the scheduling engine.

The data-loading module processes course information, offerings, room details, and academic-history information.

Curriculum parsing utilities are also provided to help extract structured information from curriculum documents.

## 4.2 Conflict Detection

The conflict-detection module identifies relationships between courses that should influence scheduling decisions.

A conflict graph is used to represent courses and their scheduling relationships.

Conceptually:

- Each node represents a course or scheduling entity.
- An edge represents a detected conflict relationship.
- Connected courses may need to be assigned different time slots.

The conflict information is used by the optimization model.

## 4.3 Constraint-Based Optimization

The scheduling engine uses Google OR-Tools CP-SAT.

The model represents scheduling decisions as variables and applies constraints to determine feasible assignments.

The optimization process considers the constraints encoded in the project, including course scheduling and conflict relationships.

## 4.4 Timetable Diversification

The project includes a diversity module that generates alternative timetable solutions.

Instead of presenting only one arrangement, the system attempts to produce multiple solutions for comparison.

## 4.5 Room Matching

The room-matching module handles classroom allocation.

It considers the room information and capacity requirements associated with scheduled sessions.

## 4.6 Independent Validation

After timetable generation, the validation module checks the generated schedules.

Validation reports and review flags help identify issues that require attention.

## 4.7 Timetable Rendering

The rendering module converts generated timetable data into a representation suitable for display.

The Flask web application provides an interface to explore the generated schedules.

# 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core application and scheduling logic |
| Google OR-Tools CP-SAT | Constraint-based optimization |
| Flask | Web application |
| HTML, CSS, JavaScript | Browser interface |
| JSON | Structured course, offering, room, and configuration data |
| Excel | Academic-history and demand data |
| PDF processing utilities | Curriculum document parsing |

The exact Python dependencies are listed in `src/requirements.txt`.

# 6. Repository Structure

The repository is organized into separate components.

```text
UniversityTimeTableGenerator/
│
├── Backend/
│   ├── apply_faculty_submission.py
│   ├── apply_rooms.py
│   ├── build_backend.py
│   ├── build_rooms.py
│   ├── check_capacity.py
│   ├── courses.json
│   ├── offerings_2026-27-odd.json
│   ├── rooms.json
│   └── ...
│
├── files/
│   ├── courses.json
│   ├── offerings_2026-27-odd.json
│   ├── rooms.json
│   ├── List_of_courses_V.2.pdf
│   ├── Synthetic_Academic_History_v2.xlsx
│   ├── README_RECONSTRUCTED_DATA.md
│   └── reconstruction_summary.json
│
├── src/
│   ├── main.py
│   ├── webapp.py
│   ├── data_loader.py
│   ├── conflict_graph.py
│   ├── cpsat_model.py
│   ├── diversity.py
│   ├── room_matching.py
│   ├── validate.py
│   ├── render_timetable.py
│   ├── slot_codes.py
│   ├── requirements.txt
│   ├── README.md
│   ├── Start Timetable App.bat
│   │
│   ├── config/
│   │   ├── slot_codes.json
│   │   └── stratum_weights.json
│   │
│   ├── data/
│   │   ├── master_curriculum.json
│   │   ├── loader_review_flags.json
│   │   └── master_curriculum_review_flags.json
│   │
│   ├── scripts/
│   │   ├── parse_curriculum_md.py
│   │   └── parse_curriculum_pdf.py
│   │
│   ├── templates/
│   │   └── index.html
│   │
│   └── output/
│       └── Generated timetable results
│
├── README.md
├── README_FIRST.md
├── HANDOVER.md
└── ...
```

### 6.1 Important Python Modules

| File | Responsibility |
|---|---|
| `main.py` | Entry point for timetable generation |
| `data_loader.py` | Loads and prepares input datasets |
| `conflict_graph.py` | Constructs course conflict relationships |
| `cpsat_model.py` | Defines and solves the scheduling optimization model |
| `diversity.py` | Generates alternative timetable solutions |
| `room_matching.py` | Handles room allocation |
| `validate.py` | Checks generated timetable validity |
| `render_timetable.py` | Prepares timetable output for display |
| `slot_codes.py` | Handles timetable slot-code information |
| `webapp.py` | Starts the Flask web application |

### 6.2 Configuration

The `config/` directory contains:

- `slot_codes.json`: Scheduling slot definitions.
- `stratum_weights.json`: Configuration weights used by the scheduling pipeline.

### 6.3 Curriculum Data

The `data/` directory contains:

- `master_curriculum.json`: Structured curriculum information.
- `loader_review_flags.json`: Data-loading review information.
- `master_curriculum_review_flags.json`: Curriculum parsing review information.

### 6.4 Scripts

The `scripts/` directory contains utilities for parsing curriculum information from PDF and Markdown sources.

### 6.5 Backend

The pre-existing `Backend/` directory contains supporting backend scripts, room and course data, and templates.

It is maintained as a separate repository component; the Python application under `src/` is the entry point documented in this README.

# 7. Input Data and Dataset Description

The application requires structured academic and scheduling information.

The primary input datasets are maintained in the root-level `files/` directory.

## 7.1 Course Information — `courses.json`

Contains structured information about courses.

Course information is used to identify the courses that must be considered during timetable generation.

## 7.2 Course Offerings — `offerings_2026-27-odd.json`

Contains the course-offering information for the reconstructed 2026–27 odd-semester dataset.

It provides the scheduling information associated with the courses being offered.

## 7.3 Room Information — `rooms.json`

Contains the available room information used by the room-allocation process.

Room capacities and other room attributes are considered when assigning venues.

## 7.4 Curriculum Reference — `List_of_courses_V.2.pdf`

This PDF is provided as a curriculum/course-list reference.

The parsing scripts can be used to extract curriculum information from supported PDF or Markdown sources.

## 7.5 Academic History — `Synthetic_Academic_History_v2.xlsx`

This workbook provides synthetic academic-history and demand data for testing.

It includes student-course records and a separate demand sheet containing pre-calculated course-wise backlog retake counts.

**Important:** This workbook contains synthetic test data. The student records and backlog counts are not official university academic records. The backlog figures were not calculated from actual student grades or examination results.

For real deployment, this workbook must be replaced or populated using verified academic information supplied by the authorized university administration.

# 8. How to Prepare Input Data

Before running the application with new academic data, prepare the datasets in the expected formats.

### 8.1 Course Dataset

Prepare course information in JSON format, using the same field structure as the existing `files/courses.json` sample.

Ensure that course codes are consistent across the input files.

### 8.2 Offering Dataset

Prepare an offering record for each course being offered in the relevant semester.

The offering information should be consistent with the course catalogue and include the scheduling details required by the application.

Use `files/offerings_2026-27-odd.json` as the sample reference.

### 8.3 Room Dataset

Prepare a JSON file containing the available classrooms and laboratories, including their capacities and relevant attributes.

Use `files/rooms.json` as the sample reference.

### 8.4 Academic-History Dataset

Prepare the academic-history workbook using the structure demonstrated in `Synthetic_Academic_History_v2.xlsx`.

The sample workbook illustrates two different types of information:

- Student-wise course registration/history records.
- Course-wise backlog retake counts by degree and discipline.

For real backlog-aware scheduling, the university must provide verified academic results and identify students who need to repeat courses. The course-wise retake demand should then be calculated from those records and entered in the expected format.

A student-course registration record alone does not establish that a student has a backlog. Grade or pass/fail information is needed to determine this accurately.

### 8.5 Data Consistency

Before running the generator, verify:

- Course codes match across all relevant datasets.
- Degree and discipline labels use consistent naming.
- Semester information is correct.
- Room capacities are accurate.
- Offering records correspond to the intended academic session.
- Backlog counts are derived from verified records when using real data.

The existing sample datasets should be treated as format references and test inputs, not as official academic records.

# 9. Installation and Local Setup

Follow these instructions to clone and run the project on a new computer.

## 9.1 Prerequisites

Install the following:

- Git
- Python 3.10 or later
- pip (Python package installer)

Python 3.13 was used successfully during local development.

Verify the installations:

```bash
git --version
python --version
pip --version
```

## 9.2 Clone the Repository

Open a terminal or PowerShell window and execute:

```bash
git clone https://github.com/utkchatterjee/UniversityTimeTableGenerator.git
```

Navigate to the project directory:

```bash
cd UniversityTimeTableGenerator
```

If you are cloning a personal fork, use your fork's GitHub URL instead.

## 9.3 Create a Virtual Environment

Navigate to the Python application directory:

```bash
cd src
```

Create a virtual environment:

```bash
python -m venv venv
```

### Windows PowerShell

Activate the environment:

```powershell
.\venv\Scripts\Activate.ps1
```

If PowerShell blocks script execution, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Then activate again:

```powershell
.\venv\Scripts\Activate.ps1
```

### Windows Command Prompt

```cmd
venv\Scripts\activate.bat
```

### Linux / macOS

```bash
source venv/bin/activate
```

## 9.4 Install Dependencies

Upgrade pip:

```bash
python -m pip install --upgrade pip
```

Install all project dependencies:

```bash
pip install -r requirements.txt
```

This installs the packages specified by the project, including the OR-Tools optimization library and Flask dependencies.

Wait for installation to complete before proceeding.

# 10. Running the Application

The project provides two main execution modes.

## 10.1 Generate Timetables from the Command Line

Make sure you are inside the `src/` directory and the virtual environment is activated.

Run:

```bash
python main.py
```

The program executes the timetable-generation pipeline.

It processes the input datasets, constructs scheduling constraints, runs the optimization process, generates timetable alternatives, and performs validation.

Generated results are saved under:

```text
src/output/
```

The application also maintains a `latest/` output directory for convenient access to the most recent results.

## 10.2 Start the Web Application

After generating timetable solutions, start the Flask application:

```bash
python webapp.py
```

The terminal should display a local development address similar to:

```text
http://127.0.0.1:5000
```

Open this address in your web browser.

The interface allows users to explore the generated master timetable.

Depending on the available interface controls, users can:

- View generated timetable events.
- Switch between available timetable solutions.
- Filter schedules by degree or discipline.
- Filter by academic year.
- Filter by room.
- Search timetable entries.
- Distinguish lecture, tutorial, and laboratory sessions using the interface legend.

Keep the terminal running while using the application.

To stop the Flask server, press:

```text
CTRL + C
```

## 10.3 Using the Windows Batch File

The project also includes:

```text
Start Timetable App.bat
```

This file provides a Windows shortcut for starting the application. Review its commands if your local Python environment or folder arrangement differs from the development setup.

# 11. Understanding the Generated Output

The `src/output/` directory stores generated timetable solutions and supporting reports.

A typical output structure is:

```text
output/
│
├── latest/
│   ├── timetable_1.json
│   ├── timetable_2.json
│   ├── timetable_3.json
│   ├── timetable_4.json
│   ├── timetable_5.json
│   ├── validation_report.json
│   └── review_flags.json
│
└── <timestamp>/
    ├── timetable_1.json
    ├── timetable_2.json
    ├── timetable_3.json
    ├── timetable_4.json
    ├── timetable_5.json
    ├── validation_report.json
    └── review_flags.json
```

### Timetable JSON Files

Each `timetable_N.json` represents a generated timetable alternative.

### Validation Report

`validation_report.json` contains the results of timetable validation.

### Review Flags

`review_flags.json` contains warnings and items that may need manual inspection.

A review flag should not automatically be interpreted as a hard scheduling conflict. It indicates that the relevant information or result deserves attention.

# 12. Validation and Review Flags

A generated timetable must be evaluated before it is considered suitable for administrative use.

The validation module checks the generated schedules against the validation rules implemented in the project.

The output reports help identify:

- Scheduling problems.
- Room-related issues.
- Data inconsistencies.
- Items requiring manual review.

An optimization solver reporting an `OPTIMAL` status means that it has found an optimal solution with respect to the mathematical model and input data provided.

It does not independently prove that the input data is accurate or that every real-world university requirement has been represented.

For this reason, the generated timetable and review reports should be inspected before operational use.

# 13. Team Collaboration and Contribution

This is a collaborative academic software project.

### Team

| Member | Contribution |
|---|---|
| Samarth Goyal ([@samarthgoyal787](https://github.com/samarthgoyal787)) | Implementation of the timetable engine (CP-SAT model, room matching, diverse solutions, validation), curriculum parsers, HTML timetable viewer and Flask web app (`src/`) |
| Utkarsh ([@utkchatterjee](https://github.com/utkchatterjee)) | System design (two-phase CP-SAT architecture, constraints and priorities); course, offering and room data backend (`Backend/`) |
| Adarsh Satyam ([@adarsh-7-satyam](https://github.com/adarsh-7-satyam)) | Repository integration, documentation and launcher updates |
| Moguluri Sai Siddhardha | Planning and research |
| Yash Bhardwaj | Planning and research |

The application has been organized into modules so that team members can work on separate areas of the system.

Possible areas of contribution include:

| Area | Responsibility |
|---|---|
| Data preprocessing | Course, curriculum, offering and academic-history preparation |
| Conflict detection | Course conflict relationships and demand analysis |
| Optimization | CP-SAT model and scheduling constraints |
| Room allocation | Classroom compatibility and capacity handling |
| Validation | Timetable verification and review reporting |
| Web interface | Flask application and timetable visualization |
| Documentation and testing | Setup instructions, test datasets and project documentation |

### Contributing Workflow

1. Fork or clone the repository.
2. Create a separate branch for your work.
3. Make changes within the relevant module.
4. Test the changes using the supplied sample datasets.
5. Review the generated timetable and validation reports.
6. Commit your changes with a meaningful commit message.
7. Push your branch and create a Pull Request.

Example:

```bash
git checkout -b feature/your-feature-name
```

After making changes:

```bash
git add .
git commit -m "Describe your changes"
git push origin feature/your-feature-name
```

Create a Pull Request on GitHub for review.

Avoid committing virtual environments, cache directories, temporary files, or generated output unless they are intentionally required.

# 14. Current Limitations and Future Improvements

The current implementation provides a working foundation for automated university timetable generation. Further improvements can make it more suitable for deployment with real institutional data.

Potential future enhancements include:

- Integration with verified student registration and academic-result databases.
- Automated calculation of backlog demand from student academic records.
- More comprehensive faculty availability and workload constraints.
- Improved handling of elective combinations and cross-department registrations.
- Additional optimization objectives for timetable quality.
- Better reporting and visualization of scheduling conflicts.
- Administrative interfaces for updating course offerings and room information.
- Automated data validation before scheduling.
- More extensive testing using real academic datasets.

---

## Important Data Disclaimer

The sample academic-history workbook and reconstructed datasets included with this repository are intended for software development and testing.

In particular, the synthetic student records and backlog retake counts must not be interpreted as actual student registrations, academic results, or official university backlog statistics.

For a real institutional deployment, these datasets must be replaced with authorized, verified university information.

---

## Project Repository

**GitHub:** https://github.com/utkchatterjee/UniversityTimeTableGenerator

Contributions, issue reports, and suggestions for improvement are welcome.

**Built collaboratively as a university academic software project.**
