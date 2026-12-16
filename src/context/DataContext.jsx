import { createContext, useContext, useState, useCallback, useEffect } from 'react';
import { generateId } from '../utils/helpers';

const DataContext = createContext(null);

export function DataProvider({ children }) {
  const [jobs, setJobs] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [companies] = useState([]);
  const [applications, setApplications] = useState([]);
  const [interviews, setInterviews] = useState([]);
  const [offers, setOffers] = useState([]);
  const [toasts, setToasts] = useState([]);

  // Clean up any legacy localStorage mock recruitment data
  useEffect(() => {
    ['jobs', 'applications', 'interviews', 'offers', 'candidates'].forEach((k) => {
      try {
        localStorage.removeItem('hiringwala_' + k);
      } catch (e) {
        // ignore
      }
    });
  }, []);

  // Toast notifications
  const addToast = useCallback((message, type = 'success', duration = 4000) => {
    const id = generateId('toast');
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, duration);
  }, []);

  const removeToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  // === JOB OPERATIONS ===
  const addJob = useCallback((job) => {
    const newJob = {
      ...job,
      id: generateId('job'),
      postedDate: new Date().toISOString().split('T')[0],
      applicants: 0,
      status: job.status || 'active',
    };
    setJobs((prev) => [newJob, ...prev]);
    addToast('Job posted successfully!');
    return newJob;
  }, [addToast]);

  const updateJob = useCallback((id, updates) => {
    setJobs((prev) => prev.map((j) => (j.id === id ? { ...j, ...updates } : j)));
    addToast('Job updated successfully!');
  }, [addToast]);

  const toggleJobStatus = useCallback((id) => {
    setJobs((prev) =>
      prev.map((j) => {
        if (j.id !== id) return j;
        const newStatus = j.status === 'Active' || j.status === 'active' ? 'Closed' : 'Active';
        return { ...j, status: newStatus };
      })
    );
    addToast('Job status toggled');
  }, [addToast]);

  const deleteJob = useCallback((id) => {
    setJobs((prev) => prev.filter((j) => j.id !== id));
    addToast('Job deleted.');
  }, [addToast]);

  // === APPLICATION OPERATIONS ===
  const addApplication = useCallback((application) => {
    const newApp = {
      ...application,
      id: generateId('app'),
      appliedDate: new Date().toISOString().split('T')[0],
      status: 'applied',
      resumeStatus: 'uploaded',
      matchScore: null,
      resumeScore: null,
      skillMatch: null,
      experienceMatch: null,
      educationMatch: null,
      keywordMatch: null,
      semanticMatch: null,
      interviewScore: null,
      finalScore: null,
      notes: '',
      timeline: [
        { event: 'Application Submitted', date: new Date().toISOString().split('T')[0], status: 'current' },
        { event: 'Resume Processing', date: null, status: 'pending' },
        { event: 'AI Matching', date: null, status: 'pending' },
        { event: 'Review', date: null, status: 'pending' },
        { event: 'Interview', date: null, status: 'pending' },
        { event: 'Final Decision', date: null, status: 'pending' },
      ],
    };
    setApplications((prev) => [newApp, ...prev]);
    // Increment job applicant count
    setJobs((prev) => prev.map((j) =>
      j.id === application.jobId ? { ...j, applicants: (j.applicants || 0) + 1 } : j
    ));
    addToast('Application submitted successfully!');
    return newApp;
  }, [addToast]);

  const updateApplication = useCallback((id, updates) => {
    setApplications((prev) => prev.map((a) => (a.id === id ? { ...a, ...updates } : a)));
  }, []);

  const updateApplicationStatus = useCallback((id, status) => {
    setApplications((prev) =>
      prev.map((a) => {
        if (a.id !== id) return a;
        const today = new Date().toISOString().split('T')[0];
        const updatedTimeline = a.timeline.map((t) => {
          if (t.status === 'current') return { ...t, status: 'completed', date: t.date || today };
          return t;
        });
        // Find the next pending item that matches the new status
        const statusEventMap = {
          'resume-processing': 'Resume Processing',
          'under-review': 'Under Review',
          'shortlisted': 'Shortlisted',
          'interview-scheduled': 'Interview Scheduled',
          'interview-completed': 'Interview Completed',
          'selected': 'Selected',
          'rejected': 'Rejected',
          'offer-released': 'Offer Released',
        };
        const eventName = statusEventMap[status];
        let found = false;
        const finalTimeline = updatedTimeline.map((t) => {
          if (!found && t.status === 'pending') {
            found = true;
            return { ...t, event: eventName || t.event, date: today, status: 'current' };
          }
          return t;
        });
        return { ...a, status, timeline: finalTimeline };
      })
    );
    addToast(`Application status updated to ${status.replace(/-/g, ' ')}`);
  }, [addToast]);

  // === INTERVIEW OPERATIONS ===
  const addInterview = useCallback((interview) => {
    const newInterview = {
      ...interview,
      id: generateId('int'),
      status: 'scheduled',
      notes: interview.notes || '',
      evaluation: null,
    };
    setInterviews((prev) => [newInterview, ...prev]);
    addToast('Interview scheduled!');
    return newInterview;
  }, [addToast]);

  const updateInterview = useCallback((id, updates) => {
    setInterviews((prev) => prev.map((i) => (i.id === id ? { ...i, ...updates } : i)));
  }, []);

  const submitEvaluation = useCallback((interviewId, evaluation) => {
    setInterviews((prev) =>
      prev.map((i) =>
        i.id === interviewId ? { ...i, evaluation, status: 'completed' } : i
      )
    );
    addToast('Interview evaluation submitted!');
  }, [addToast]);

  // === OFFER OPERATIONS ===
  const addOffer = useCallback((offer) => {
    const newOffer = {
      ...offer,
      id: generateId('offer'),
      status: offer.status || 'draft',
      createdDate: new Date().toISOString().split('T')[0],
    };
    setOffers((prev) => [newOffer, ...prev]);
    addToast('Offer letter created!');
    return newOffer;
  }, [addToast]);

  const updateOffer = useCallback((id, updates) => {
    setOffers((prev) => prev.map((o) => (o.id === id ? { ...o, ...updates } : o)));
  }, []);

  const releaseOffer = useCallback((id) => {
    const today = new Date().toISOString().split('T')[0];
    setOffers((prev) =>
      prev.map((o) => (o.id === id ? { ...o, status: 'released', releasedDate: today } : o))
    );
    addToast('Offer released to candidate!');
  }, [addToast]);

  // === CANDIDATE OPERATIONS ===
  const updateCandidate = useCallback((id, updates) => {
    setCandidates((prev) => prev.map((c) => (c.id === id ? { ...c, ...updates } : c)));
  }, []);

  // === HELPER GETTERS ===
  const getJobById = useCallback((id) => jobs.find((j) => j.id === id), [jobs]);
  const getCandidateById = useCallback((id) => candidates.find((c) => c.id === id), [candidates]);
  const getCompanyById = useCallback((id) => companies.find((c) => c.id === id), [companies]);
  const getApplicationById = useCallback((id) => applications.find((a) => a.id === id), [applications]);
  const getApplicationsByJob = useCallback((jobId) => applications.filter((a) => a.jobId === jobId), [applications]);
  const getApplicationsByCandidate = useCallback((candidateId) => applications.filter((a) => a.candidateId === candidateId), [applications]);
  const getInterviewsByApplication = useCallback((appId) => interviews.filter((i) => i.applicationId === appId), [interviews]);
  const getInterviewsByCandidate = useCallback((candidateId) => interviews.filter((i) => i.candidateId === candidateId), [interviews]);
  const getOffersByCandidate = useCallback((candidateId) => offers.filter((o) => o.candidateId === candidateId), [offers]);

  // === STATISTICS ===
  const getHRStats = useCallback(() => {
    const totalJobs = jobs.length;
    const activeJobs = jobs.filter((j) => j.status === 'active').length;
    const totalApplications = applications.length;
    const processed = applications.filter((a) => a.resumeStatus === 'processed').length;
    const shortlisted = applications.filter((a) =>
      ['shortlisted', 'interview-scheduled', 'interview-completed', 'selected', 'offer-released', 'offer-accepted'].includes(a.status)
    ).length;
    const interviewCount = interviews.length;
    const hired = applications.filter((a) => ['selected', 'offer-released', 'offer-accepted'].includes(a.status)).length;
    return { totalJobs, activeJobs, totalApplications, processed, shortlisted, interviewCount, hired };
  }, [jobs, applications, interviews]);

  const getCandidateStats = useCallback((candidateId) => {
    const myApps = applications.filter((a) => a.candidateId === candidateId);
    return {
      totalApplications: myApps.length,
      shortlisted: myApps.filter((a) => ['shortlisted', 'interview-scheduled', 'interview-completed', 'selected', 'offer-released'].includes(a.status)).length,
      interviews: interviews.filter((i) => i.candidateId === candidateId).length,
      offers: offers.filter((o) => o.candidateId === candidateId).length,
    };
  }, [applications, interviews, offers]);

  // === RESET DATA ===
  const resetData = useCallback(() => {
    setJobs(defaultJobs);
    setCandidates(defaultCandidates);
    setApplications(defaultApplications);
    setInterviews(defaultInterviews);
    setOffers(defaultOffers);
    saveToStorage('jobs', defaultJobs);
    saveToStorage('candidates', defaultCandidates);
    saveToStorage('applications', defaultApplications);
    saveToStorage('interviews', defaultInterviews);
    saveToStorage('offers', defaultOffers);
    addToast('Data reset to defaults.');
  }, [addToast]);

  return (
    <DataContext.Provider
      value={{
        // Data
        jobs, candidates, companies, applications, interviews, offers, toasts,
        // Job ops
        addJob, updateJob, toggleJobStatus, deleteJob,
        // Application ops
        addApplication, updateApplication, updateApplicationStatus,
        // Interview ops
        addInterview, updateInterview, submitEvaluation,
        // Offer ops
        addOffer, updateOffer, releaseOffer,
        // Candidate ops
        updateCandidate,
        // Getters
        getJobById, getCandidateById, getCompanyById, getApplicationById,
        getApplicationsByJob, getApplicationsByCandidate,
        getInterviewsByApplication, getInterviewsByCandidate, getOffersByCandidate,
        // Stats
        getHRStats, getCandidateStats,
        // Toast
        addToast, removeToast,
        // Reset
        resetData,
      }}
    >
      {children}
    </DataContext.Provider>
  );
}

export function useData() {
  const context = useContext(DataContext);
  if (!context) {
    throw new Error('useData must be used within a DataProvider');
  }
  return context;
}

export default DataContext;
