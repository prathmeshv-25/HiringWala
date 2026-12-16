import LandingNavbar from '../components/landing/LandingNavbar';
import Hero from '../components/landing/Hero';
import FeaturedJobs from '../components/landing/FeaturedJobs';
import HowItWorks from '../components/landing/HowItWorks';
import Stats from '../components/landing/Stats';
import Testimonials from '../components/landing/Testimonials';
import Footer from '../components/landing/Footer';

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-900 flex flex-col">
      <LandingNavbar />
      <Hero />
      <div id="features">
        <FeaturedJobs />
        <HowItWorks />
      </div>
      <div id="pricing">
        <Stats />
      </div>
      <div id="about">
        <Testimonials />
      </div>
      <Footer />
    </div>
  );
}
