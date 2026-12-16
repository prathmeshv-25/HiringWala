import os
import re
import pdfplumber

resume_dir = r"d:\Projects\cccccccc\HiringWala\hiringwala_dummy_resumes"
files = sorted([f for f in os.listdir(resume_dir) if f.endswith(".pdf")])

all_candidates = []

for filename in files:
    filepath = os.path.join(resume_dir, filename)
    with pdfplumber.open(filepath) as pdf:
        num_pages = len(pdf.pages)
        for i in range(0, num_pages, 2):
            p1 = pdf.pages[i].extract_text() or ""
            p2 = pdf.pages[i+1].extract_text() if i + 1 < num_pages else ""
            full_text = p1 + "\n" + p2
            
            lines = [line.strip() for line in p1.split("\n") if line.strip()]
            header = lines[0] if lines else ""
            
            # Name and Candidate ID
            cand_id_match = re.search(r"Candidate ID:\s*([^\s\n]+)", header)
            cand_id = cand_id_match.group(1).strip() if cand_id_match else ""
            name = header.split("Candidate ID")[0].strip() if "Candidate ID" in header else header
            
            # Email
            email_match = re.search(r"Email:\s*([^\s|]+)", p1)
            email = email_match.group(1).strip() if email_match else ""
            
            # Phone
            phone_match = re.search(r"Phone:\s*([^\s|]+(?:\s+[^\s|]+)*)", p1)
            phone = phone_match.group(1).strip() if phone_match else ""
            
            # Experience
            exp_match = re.search(r"Experience:\s*([^\n|]+)", p1)
            exp_str = exp_match.group(1).strip() if exp_match else ""
            
            # Role / Headline
            # Typically 2nd or 3rd line: e.g. "Frontend Developer", "Full Stack Developer"
            role = ""
            for l in lines[1:4]:
                if not l.startswith("Experience:") and not l.startswith("Phone:") and not l.startswith("Candidate ID"):
                    role = l
                    break
                    
            # LinkedIn, GitHub, Portfolio
            linkedin_match = re.search(r"LinkedIn:\s*([^\s|]+)", p1)
            github_match = re.search(r"GitHub:\s*([^\s|]+)", p1)
            portfolio_match = re.search(r"Portfolio:\s*([^\s|\n]+)", p1)
            
            # College / Degree / Education
            college_match = re.search(r"(?:B\.Tech|B\.E\.|M\.Tech|BCA|MCA|B\.Sc|M\.Sc|Bachelor|Master)[^\n]+", full_text)
            education = college_match.group(0).strip() if college_match else ""
            
            # Location
            loc_match = re.search(r"Preferred Locations\s+([^\n]+)", full_text)
            location = loc_match.group(1).strip() if loc_match else ""
            if not location:
                addr_match = re.search(r"Address:\s*([^\n]+)", p1)
                location = addr_match.group(1).strip() if addr_match else ""

            all_candidates.append({
                "source_file": filename,
                "page_start": i + 1,
                "page_end": i + 2,
                "candidate_id": cand_id,
                "name": name,
                "email": email,
                "phone": phone,
                "role": role,
                "experience": exp_str,
                "linkedin": linkedin_match.group(1).strip() if linkedin_match else "",
                "github": github_match.group(1).strip() if github_match else "",
                "portfolio": portfolio_match.group(1).strip() if portfolio_match else "",
                "education": education,
                "location": location,
                "full_text": full_text
            })

print(f"Total candidates found: {len(all_candidates)}")
for c in all_candidates:
    print(f"{c['candidate_id']} | {c['name']} | {c['email']} | {c['phone']} | {c['role']} | Exp: {c['experience']}")
