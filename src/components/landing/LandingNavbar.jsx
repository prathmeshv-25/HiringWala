import { useState, useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Globe, ChevronDown, Menu, X, Building2, User, Sparkles, Check } from 'lucide-react';

const LANGUAGES = [
  { code: 'en', name: 'English' },
  { code: 'hi', name: 'Hindi (हिंदी)' },
  { code: 'es', name: 'Spanish (Español)' },
  { code: 'fr', name: 'French (Français)' },
];

export default function LandingNavbar() {
  const [activeTab, setActiveTab] = useState('Home');
  const [langOpen, setLangOpen] = useState(false);
  const [selectedLang, setSelectedLang] = useState('English');
  const [signInOpen, setSignInOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  const langRef = useRef(null);
  const signInRef = useRef(null);
  const location = useLocation();

  // Scroll detection for backdrop styling
  useEffect(() => {
    const handleScroll = () => {
      setScrolled(window.scrollY > 20);
    };
    window.addEventListener('scroll', handleScroll);
    return () => window.removeEventListener('scroll', handleScroll);
  }, []);

  // Close dropdowns on outside click
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (langRef.current && !langRef.current.contains(e.target)) {
        setLangOpen(false);
      }
      if (signInRef.current && !signInRef.current.contains(e.target)) {
        setSignInOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const navLinks = [
    { name: 'Home', href: '#' },
    { name: 'Features', href: '#features' },
    { name: 'Pricing', href: '#pricing' },
    { name: 'About', href: '#about' },
  ];

  const handleNavClick = (name, href) => {
    setActiveTab(name);
    setMobileMenuOpen(false);
    if (href.startsWith('#')) {
      const el = document.querySelector(href);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth' });
      }
    }
  };

  return (
    <header
      className={`sticky top-0 z-50 transition-all duration-300 ${
        scrolled
          ? 'bg-slate-950/90 backdrop-blur-md border-b border-slate-800/80 shadow-lg shadow-black/20'
          : 'bg-slate-900/95 backdrop-blur-sm border-b border-slate-800/50'
      }`}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-18">
          {/* Left Group: Brand Logo & Navigation Links directly after it */}
          <div className="flex items-center gap-10 lg:gap-14">
            <Link
              to="/"
              onClick={() => handleNavClick('Home', '#')}
              className="flex items-center gap-3 group shrink-0"
            >
              <div className="relative w-8 h-8 flex items-center justify-center transition-transform group-hover:scale-105">
                <img
                  src="/favicon.svg"
                  alt="HiringWala Logo"
                  className="w-8 h-8 object-contain drop-shadow-[0_0_8px_rgba(134,59,255,0.5)]"
                />
              </div>
              <span className="font-bold text-xl sm:text-2xl text-white tracking-tight leading-none">
                HiringWala
              </span>
            </Link>

            {/* Navigation Links placed on left side after brand */}
            <nav className="hidden md:flex items-center space-x-7 lg:space-x-9">
              {navLinks.map((link) => {
                const isActive = activeTab === link.name;
                return (
                  <div key={link.name} className="relative py-2">
                    <a
                      href={link.href}
                      onClick={() => handleNavClick(link.name, link.href)}
                      className={`text-sm font-medium transition-colors cursor-pointer ${
                        isActive ? 'text-white font-semibold' : 'text-slate-300 hover:text-white'
                      }`}
                    >
                      {link.name}
                    </a>

                    {/* Active Indicator Underline */}
                    {isActive && (
                      <span className="absolute bottom-0 inset-x-0 h-0.5 bg-gradient-to-r from-primary-400 via-indigo-300 to-purple-400 rounded-full shadow-[0_0_8px_rgba(129,140,248,0.9)] animate-scale-in" />
                    )}
                  </div>
                );
              })}
            </nav>
          </div>

          {/* Right: Language Selector & Sign In Button */}
          <div className="hidden md:flex items-center space-x-6">
            {/* Language Dropdown */}
            <div className="relative" ref={langRef}>
              <button
                type="button"
                onClick={() => setLangOpen(!langOpen)}
                className="flex items-center gap-2 text-sm font-medium text-slate-300 hover:text-white transition-colors py-1.5 focus:outline-none"
              >
                <Globe className="w-4 h-4 text-slate-400" />
                <span>{selectedLang}</span>
                <ChevronDown
                  className={`w-3.5 h-3.5 text-slate-400 transition-transform duration-200 ${
                    langOpen ? 'rotate-180 text-white' : ''
                  }`}
                />
              </button>

              {langOpen && (
                <div className="absolute right-0 mt-2 w-44 rounded-xl bg-slate-900 border border-slate-700/80 shadow-2xl py-1.5 z-50 backdrop-blur-xl animate-fade-in">
                  {LANGUAGES.map((lang) => (
                    <button
                      key={lang.code}
                      onClick={() => {
                        setSelectedLang(lang.name.split(' ')[0]);
                        setLangOpen(false);
                      }}
                      className="w-full flex items-center justify-between px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800 hover:text-white text-left transition-colors"
                    >
                      <span>{lang.name}</span>
                      {selectedLang === lang.name.split(' ')[0] && (
                        <Check className="w-3.5 h-3.5 text-teal-400" />
                      )}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Sign In Dropdown Button */}
            <div className="relative" ref={signInRef}>
              <button
                type="button"
                onClick={() => setSignInOpen(!signInOpen)}
                className="px-5 py-1.5 rounded-full border border-slate-700/90 text-sm font-medium text-slate-100 hover:text-white hover:border-slate-500 hover:bg-slate-800/80 transition-all duration-200 shadow-xs focus:outline-none"
              >
                Sign In
              </button>

              {signInOpen && (
                <div className="absolute right-0 mt-2 w-56 rounded-2xl bg-slate-900 border border-slate-700/80 shadow-2xl p-2 z-50 backdrop-blur-xl animate-fade-in space-y-1">
                  <div className="px-3 py-1.5 text-[10px] font-bold tracking-wider uppercase text-slate-400">
                    Choose Portal
                  </div>
                  <Link
                    to="/candidate/login"
                    onClick={() => setSignInOpen(false)}
                    className="flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-slate-800 text-slate-200 hover:text-white transition-colors group"
                  >
                    <div className="w-8 h-8 rounded-lg bg-teal-500/10 border border-teal-500/30 flex items-center justify-center text-teal-400 group-hover:bg-teal-500/20">
                      <User className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-white">Candidate Portal</p>
                      <p className="text-[10px] text-slate-400">Apply & track jobs</p>
                    </div>
                  </Link>

                  <Link
                    to="/hr/login"
                    onClick={() => setSignInOpen(false)}
                    className="flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-slate-800 text-slate-200 hover:text-white transition-colors group"
                  >
                    <div className="w-8 h-8 rounded-lg bg-indigo-500/10 border border-indigo-500/30 flex items-center justify-center text-indigo-400 group-hover:bg-indigo-500/20">
                      <Building2 className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="text-xs font-semibold text-white">Recruiter Portal</p>
                      <p className="text-[10px] text-slate-400">Manage jobs & rankings</p>
                    </div>
                  </Link>
                </div>
              )}
            </div>
          </div>

          {/* 4. Mobile Menu Button */}
          <div className="flex md:hidden items-center space-x-3">
            <Link
              to="/candidate/login"
              className="px-3.5 py-1 text-xs font-medium rounded-full border border-slate-700 text-white"
            >
              Sign In
            </Link>
            <button
              type="button"
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
              className="p-2 text-slate-400 hover:text-white rounded-lg focus:outline-none"
            >
              {mobileMenuOpen ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
            </button>
          </div>
        </div>

        {/* 5. Mobile Navigation Drawer */}
        {mobileMenuOpen && (
          <div className="md:hidden py-4 border-t border-slate-800 space-y-3 animate-fade-in">
            <nav className="flex flex-col space-y-2">
              {navLinks.map((link) => (
                <a
                  key={link.name}
                  href={link.href}
                  onClick={() => handleNavClick(link.name, link.href)}
                  className={`px-3 py-2 rounded-lg text-sm font-medium ${
                    activeTab === link.name
                      ? 'bg-slate-800 text-white font-semibold'
                      : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
                  }`}
                >
                  {link.name}
                </a>
              ))}
            </nav>

            <div className="pt-3 border-t border-slate-800 flex flex-col gap-2">
              <Link
                to="/candidate/login"
                onClick={() => setMobileMenuOpen(false)}
                className="w-full flex items-center justify-center gap-2 px-4 py-2 text-xs font-semibold rounded-lg bg-slate-800 text-white hover:bg-slate-700"
              >
                <User className="w-3.5 h-3.5 text-teal-400" />
                Candidate Portal Login
              </Link>
              <Link
                to="/hr/login"
                onClick={() => setMobileMenuOpen(false)}
                className="w-full flex items-center justify-center gap-2 px-4 py-2 text-xs font-semibold rounded-lg bg-primary-600 text-white hover:bg-primary-500"
              >
                <Building2 className="w-3.5 h-3.5" />
                Recruiter Portal Login
              </Link>
            </div>
          </div>
        )}
      </div>
    </header>
  );
}
